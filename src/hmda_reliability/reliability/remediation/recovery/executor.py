"""외부 승인된 복구를 실행하고 파티션 내용 식별자를 검증한다."""

from __future__ import annotations

from contextlib import nullcontext
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal, NamedTuple

import duckdb
from pydantic import ValidationError

from hmda_reliability.data_platform.duckdb import (
    DuckDBConnectionManager,
    DuckDBMutationLockError,
    current_database_path,
    database_mutation_lock,
)
from hmda_reliability.data_platform.sql import qualify_table_name, quote_string_literal
from hmda_reliability.hmda_data import (
    PartitionContentIdentity,
    load_hmda_loans_partition,
    partition_content_identity,
    partition_max_ingested_at,
)
from hmda_reliability.hmda_data.errors import HMDADataLoadError, HMDAStalePartitionError
from hmda_reliability.logger import get_logger
from hmda_reliability.reliability.assessment.profiling import create_profile_snapshot
from hmda_reliability.reliability.contracts import (
    FreshnessMeasurementStatus,
    FreshnessObservation,
    FreshnessRecoveryBinding,
    ProfileSnapshot,
    RecoveryProposal,
    can_execute_risky_action,
)
from hmda_reliability.reliability.errors import (
    ApprovalGateError,
    ApprovalGateReason,
    BackfillValidationError,
    ProfileSnapshotError,
)
from hmda_reliability.reliability.remediation.recovery.committed_state import (
    committed_state_reader,
    preserve_failure_on_cleanup,
)
from hmda_reliability.reliability.remediation.recovery.profile_scope import (
    ensure_recovery_profile_population,
)
from hmda_reliability.reliability.remediation.recovery.request import (
    ApprovedBackfillRequest,
)
from hmda_reliability.reliability.remediation.recovery.result import (
    BackfillValidationResult,
)

_LOGGER = get_logger(__name__)
_REQUIRED_APPROVAL_ACTIONS = frozenset(
    {"overwrite_partition", "rerun_profile_snapshot"}
)


class _PartitionState(NamedTuple):
    identity: PartitionContentIdentity
    freshness_at: datetime | None

    def compare(
        self, proposal: RecoveryProposal
    ) -> Literal["expected_after", "approved_before", "diverged"]:
        """두 상태가 같으면 재실행을 우선한다. 지연 복구만 시각까지 대조한다."""
        binding = proposal.freshness_binding
        if self.identity == proposal.expected_after_identity and (
            binding is None or self.freshness_at == binding.expected_after_freshness_at
        ):
            return "expected_after"
        if self.identity == proposal.approved_before_identity and (
            binding is None or self.freshness_at == binding.approved_before.freshness_at
        ):
            return "approved_before"
        return "diverged"


class _CompletedBackfill(NamedTuple):
    mutation_state: Literal["partition_changed", "already_recovered"]
    row_count: int


class ApprovalBackfillValidator:
    """파일 경로는 잠금 안에서 연결을 열고 닫는다.

    열린 파일 연결을 넘기는 호출자는 연결을 열기 전부터 닫을 때까지
    공통 mutation lock을 유지해야 한다.
    """

    def __init__(self, connection: duckdb.DuckDBPyConnection | str | Path) -> None:
        self._target = connection

    def execute(self, request: ApprovedBackfillRequest) -> BackfillValidationResult:
        """후보와 대상 접근 전에 승인을 확인하고 잠금 안에서 재검증을 마친다."""
        request = _ensure_approved(request)
        if isinstance(self._target, str | Path):
            database_path = (
                None if str(self._target) == ":memory:" else Path(self._target)
            )
            connection_context = DuckDBConnectionManager(database_path)
        else:
            try:
                database_path = current_database_path(self._target)
            except duckdb.Error as exc:
                raise BackfillValidationError(
                    "backfill target database를 확인할 수 없습니다."
                ) from exc
            connection_context = nullcontext(self._target)

        completed_result = None
        try:
            with (
                database_mutation_lock(database_path),
                preserve_failure_on_cleanup(connection_context) as connection,
            ):
                completed_result = _execute_locked(connection, request, database_path)
            return completed_result
        except (DuckDBMutationLockError, duckdb.Error) as exc:
            lock_error = isinstance(exc, DuckDBMutationLockError)
            if completed_result is None:
                raise BackfillValidationError(
                    "backfill target mutation lock을 획득할 수 없습니다."
                    if lock_error
                    else _execution_failure(request)
                ) from exc
            raise BackfillValidationError(
                "backfill 완료 후 target mutation lock 해제에 실패했습니다."
                if lock_error
                else "backfill 완료 후 target database 연결 종료에 실패했습니다.",
                mutation_state=completed_result.mutation_state,
                reconciliation_action="resume_verification",
                context=completed_result.model_dump(mode="json"),
            ) from exc


def execute_approved_backfill(
    connection: duckdb.DuckDBPyConnection | str | Path,
    request: ApprovedBackfillRequest,
) -> BackfillValidationResult:
    """복구 게이트를 적용하고 내용 식별자 기반의 검증 증거를 반환한다.

    파일 경로와 호출자 소유 연결의 lock 규칙은 ``ApprovalBackfillValidator``를
    따른다.
    """

    return ApprovalBackfillValidator(connection).execute(request)


def _execute_locked(
    connection: duckdb.DuckDBPyConnection,
    request: ApprovedBackfillRequest,
    database_path: Path | None,
) -> BackfillValidationResult:
    completed = None
    try:
        with preserve_failure_on_cleanup(TemporaryDirectory()) as directory:
            candidate = _stage_approved_candidate_source(request, Path(directory))
            completed = _apply_or_resume(connection, request, candidate, database_path)
            snapshot = create_profile_snapshot(connection, request.profile_request)
        actual_identity = _partition_identity(connection, request)
    except (ProfileSnapshotError, OSError, HMDADataLoadError, duckdb.Error) as exc:
        if completed is None:
            raise BackfillValidationError(_execution_failure(request)) from exc
        raise _verification_failure(connection, request, completed, exc) from exc

    return _validation_result(request, completed, snapshot, actual_identity)


def _apply_or_resume(
    connection: duckdb.DuckDBPyConnection,
    request: ApprovedBackfillRequest,
    candidate: Path,
    database_path: Path | None,
) -> _CompletedBackfill:
    current = _read_partition(connection, request)
    ensure_recovery_profile_population(connection, request.profile_request)
    binding = request.proposal.freshness_binding
    state = current.compare(request.proposal)
    observation = (
        _freshness_observation(
            freshness_at=current.freshness_at,
            observed_at=request.profile_request.observed_at,
            failure_reason=(
                ApprovalGateReason.DIVERGED_TARGET
                if state == "diverged"
                else ApprovalGateReason.INCOMPLETE_APPROVAL
            ),
        )
        if binding
        else None
    )
    if state == "expected_after":
        if (
            binding
            and observation
            and not _freshness_is_acceptable(observation, binding.max_age_minutes)
        ):
            raise ApprovalGateError(
                "replay freshness가 만료되어 새 validation과 approval이 필요합니다.",
                reason=ApprovalGateReason.STALE_TARGET,
            )
        return _CompletedBackfill("already_recovered", current.identity.row_count)
    if state != "approved_before":
        raise ApprovalGateError(
            "recovery target이 approved before/after state와 다른 diverged state입니다."
            if binding is None
            else "freshness recovery target이 approved compound state와 달라 "
            "새 validation과 approval이 필요합니다.",
            reason=ApprovalGateReason.DIVERGED_TARGET,
        )

    _LOGGER.info(
        "recovery partition overwrite attempt",
        extra={
            "incident_id": request.approval.incident_id,
            "approval_id": request.approval.approval_id,
            "source_year": request.source_year,
            "table_name": request.table_name,
        },
    )
    # 적재기가 교체 트랜잭션 안에서 승인된 원본을 한 번 더 대조한다.
    try:
        row_count = load_hmda_loans_partition(
            connection,
            [candidate],
            request.source_year,
            source_file=request.source_file,
            table_name=request.table_name,
            expected_identity=request.proposal.approved_before_identity,
            preserve_source_metadata=True,
            **(
                {"expected_max_ingested_at": current.freshness_at}
                if binding is not None
                else {}
            ),
        )
    except HMDAStalePartitionError as exc:
        raise ApprovalGateError(
            "recovery target이 승인 후 변경되어 새 validation과 approval이 필요합니다.",
            reason=ApprovalGateReason.STALE_TARGET,
        ) from exc
    except (HMDADataLoadError, duckdb.Error) as exc:
        # 적재기는 COMMIT 후에 행 수를 읽는다. 예외만으로 롤백을 단정할 수 없다.
        raise _load_failure(connection, database_path, request) from exc
    return _CompletedBackfill("partition_changed", row_count)


def _partition_identity(
    connection: duckdb.DuckDBPyConnection, request: ApprovedBackfillRequest
) -> PartitionContentIdentity:
    return partition_content_identity(
        connection,
        table_name=request.table_name,
        source_year=request.source_year,
        source_file=request.source_file,
    )


def _read_partition(
    connection: duckdb.DuckDBPyConnection, request: ApprovedBackfillRequest
) -> _PartitionState:
    identity = _partition_identity(connection, request)
    freshness_at = None
    if request.proposal.freshness_binding is not None:
        freshness_at = partition_max_ingested_at(
            connection,
            table_name=request.table_name,
            source_year=request.source_year,
            source_file=request.source_file,
        )
    return _PartitionState(identity, freshness_at)


def _execution_failure(request: ApprovedBackfillRequest) -> str:
    return (
        "승인된 backfill validation 실행에 실패했습니다: "
        f"incident_id={request.approval.incident_id}, source_year={request.source_year}"
    )


def _load_failure(
    connection: duckdb.DuckDBPyConnection,
    database_path: Path | None,
    request: ApprovedBackfillRequest,
) -> BackfillValidationError:
    try:
        with committed_state_reader(connection, database_path) as reader:
            actual = _read_partition(reader, request)
    except duckdb.Error as exc:
        return BackfillValidationError(
            _execution_failure(request),
            mutation_state="not_reported",
            reconciliation_action="request_new_validation_and_approval",
            context={"target_state": "unavailable", "state_error": str(exc)},
        )
    state = actual.compare(request.proposal)
    if state == "expected_after":
        mutation_state, action = "partition_changed", "resume_verification"
    elif state == "approved_before":
        mutation_state, action = None, None
    else:
        mutation_state, action = "not_reported", "request_new_validation_and_approval"
    return BackfillValidationError(
        _execution_failure(request),
        mutation_state=mutation_state,
        reconciliation_action=action,
        context={
            "target_state": state,
            "actual_identity": actual.identity.model_dump(mode="json"),
            "actual_freshness_at": actual.freshness_at.isoformat()
            if actual.freshness_at
            else None,
        },
    )


def _verification_failure(
    connection: duckdb.DuckDBPyConnection,
    request: ApprovedBackfillRequest,
    completed: _CompletedBackfill,
    error: Exception,
) -> BackfillValidationError:
    proposal = request.proposal
    binding = proposal.freshness_binding
    if isinstance(error, ProfileSnapshotError):
        operation, error_key = "profile validation", "profile_error"
    elif isinstance(error, OSError):
        operation, error_key = "staging cleanup", "cleanup_error"
    else:
        operation, error_key = "state verification", "verification_error"

    context: dict[str, object] = {
        "execution_mutation_state": completed.mutation_state,
        error_key: str(error),
        "expected_after_identity": proposal.expected_after_identity.model_dump(
            mode="json"
        ),
        "expected_after_freshness_at": (
            binding.expected_after_freshness_at.isoformat() if binding else None
        ),
    }
    if isinstance(error, OSError) and isinstance(
        error.__context__, ProfileSnapshotError
    ):
        context["profile_error"] = str(error.__context__)
    try:
        actual = _read_partition(connection, request)
    except duckdb.Error as state_error:
        actual = None
        context["state_error"] = str(state_error)
    state = actual.compare(proposal) if actual else "unavailable"
    context.update(
        target_state=state,
        actual_identity=actual.identity.model_dump(mode="json") if actual else None,
        actual_freshness_at=(
            actual.freshness_at.isoformat() if actual and actual.freshness_at else None
        ),
    )
    # 기존 프로파일 오류는 기대 상태와 다르면 같은 상태명을 사용한다.
    diverged = state in {"approved_before", "diverged"}
    return BackfillValidationError(
        f"partition commit 후 {operation}에 실패했습니다: "
        f"incident_id={request.approval.incident_id}, "
        f"source_year={request.source_year}",
        mutation_state=(
            "diverged_after_profile_failure"
            if diverged and isinstance(error, ProfileSnapshotError)
            else completed.mutation_state
        ),
        reconciliation_action=(
            "request_new_validation_and_approval" if diverged else "resume_verification"
        ),
        context=context,
    )


def _validation_result(
    request: ApprovedBackfillRequest,
    completed: _CompletedBackfill,
    snapshot: ProfileSnapshot,
    actual_identity: PartitionContentIdentity,
) -> BackfillValidationResult:
    proposal = request.proposal
    binding = proposal.freshness_binding
    freshness = _snapshot_freshness_observation(snapshot) if binding else None
    changed = completed.mutation_state == "partition_changed"
    return BackfillValidationResult(
        approval_id=request.approval.approval_id,
        incident_id=request.approval.incident_id,
        partition=str(request.source_year),
        row_count=completed.row_count,
        profile_snapshot=snapshot,
        approved_before_identity=proposal.approved_before_identity,
        expected_after_identity=proposal.expected_after_identity,
        actual_identity=actual_identity,
        mutation_state=completed.mutation_state,
        reconciliation_action="overwrite_partition"
        if changed
        else "resume_verification",
        validation_passed=actual_identity == proposal.expected_after_identity,
        approved_before_freshness=binding.approved_before if binding else None,
        expected_after_freshness_at=binding.expected_after_freshness_at
        if binding
        else None,
        actual_freshness=freshness,
        freshness_validation_passed=(
            _freshness_matches_binding(freshness, binding)
            if binding and freshness
            else None
        ),
        executed_actions=(
            ["overwrite_partition", "rerun_profile_snapshot"]
            if changed
            else ["rerun_profile_snapshot"]
        ),
    )


def _ensure_approved(
    request: ApprovedBackfillRequest,
) -> ApprovedBackfillRequest:
    try:
        request = ApprovedBackfillRequest.model_validate(
            request.model_dump(warnings=False)
        )
    except ValidationError as exc:
        raise ApprovalGateError(
            "backfill approval, recovery proposal 또는 profile request contract가 "
            "유효하지 않습니다.",
            reason=ApprovalGateReason.INCOMPLETE_APPROVAL,
        ) from exc
    approval, proposal = request.approval, request.proposal
    if not can_execute_risky_action(approval):
        msg = (
            "승인되지 않은 backfill 요청입니다: "
            f"approval_id={approval.approval_id}, "
            f"status={approval.status}"
        )
        raise ApprovalGateError(msg, reason=ApprovalGateReason.INCOMPLETE_APPROVAL)
    if approval.recovery_proposal != proposal:
        raise ApprovalGateError(
            "backfill approval의 recovery proposal이 일치하지 않습니다.",
            reason=ApprovalGateReason.INCOMPLETE_APPROVAL,
        )
    if (
        request.table_name != proposal.table_name
        or request.source_year != proposal.source_year
        or request.source_file != proposal.source_file
    ):
        raise ApprovalGateError(
            "backfill request의 target scope가 승인된 proposal과 일치하지 않습니다.",
            reason=ApprovalGateReason.INCOMPLETE_APPROVAL,
        )
    if approval.incident_id != proposal.incident_id:
        raise ApprovalGateError(
            "backfill approval의 incident가 proposal과 일치하지 않습니다.",
            reason=ApprovalGateReason.INCOMPLETE_APPROVAL,
        )
    missing_actions = _REQUIRED_APPROVAL_ACTIONS.difference(approval.requested_actions)
    if missing_actions:
        joined_actions = ", ".join(sorted(missing_actions))
        msg = f"backfill 승인에 필요한 action이 없습니다: {joined_actions}"
        raise ApprovalGateError(msg, reason=ApprovalGateReason.INCOMPLETE_APPROVAL)
    proposal_missing_actions = _REQUIRED_APPROVAL_ACTIONS.difference(
        proposal.target_actions
    )
    if proposal_missing_actions:
        joined_actions = ", ".join(sorted(proposal_missing_actions))
        raise ApprovalGateError(
            f"recovery proposal에 필요한 action이 없습니다: {joined_actions}",
            reason=ApprovalGateReason.INCOMPLETE_APPROVAL,
        )
    return request


def _stage_approved_candidate_source(
    request: ApprovedBackfillRequest,
    temporary_directory: Path,
) -> Path:
    """Materialize the approved candidate into temporary Parquet before mutation."""

    source_connection = duckdb.connect(":memory:")
    staged_source_path = temporary_directory / "approved-candidate.parquet"
    binding = request.proposal.freshness_binding
    try:
        load_hmda_loans_partition(
            source_connection,
            request.source_paths,
            request.source_year,
            source_file=request.source_file,
            table_name=request.table_name,
            preserve_source_metadata=binding is not None,
        )
        source_identity = _partition_identity(source_connection, request)
        if source_identity != request.proposal.candidate_identity:
            raise ApprovalGateError(
                "recovery source가 승인된 candidate content와 일치하지 않습니다.",
                reason=ApprovalGateReason.INVALID_CANDIDATE,
            )
        ensure_recovery_profile_population(source_connection, request.profile_request)
        if binding is not None:
            candidate_freshness_at = partition_max_ingested_at(
                source_connection,
                table_name=request.table_name,
                source_year=request.source_year,
                source_file=request.source_file,
            )
            candidate_observation = _freshness_observation(
                freshness_at=candidate_freshness_at,
                observed_at=request.profile_request.observed_at,
                failure_reason=ApprovalGateReason.INVALID_CANDIDATE,
            )
            if candidate_freshness_at != binding.expected_after_freshness_at:
                raise ApprovalGateError(
                    "candidate freshness가 승인된 expected timestamp와 다릅니다.",
                    reason=ApprovalGateReason.INVALID_CANDIDATE,
                )
            if not _freshness_is_acceptable(
                candidate_observation,
                binding.max_age_minutes,
            ):
                raise ApprovalGateError(
                    "candidate freshness가 max age를 충족하지 않아 새 validation이 "
                    "필요합니다.",
                    reason=ApprovalGateReason.INVALID_CANDIDATE,
                )
        staged_source_literal = quote_string_literal(staged_source_path.as_posix())
        source_connection.execute(
            f"COPY {qualify_table_name(request.table_name)} "
            f"TO {staged_source_literal} (FORMAT PARQUET)"
        )
    finally:
        source_connection.close()
    return staged_source_path


def _freshness_observation(
    *,
    freshness_at: datetime | None,
    observed_at: datetime,
    failure_reason: ApprovalGateReason,
) -> FreshnessObservation:
    try:
        return FreshnessObservation(
            freshness_status=(
                FreshnessMeasurementStatus.MEASURED
                if freshness_at is not None
                else FreshnessMeasurementStatus.UNAVAILABLE
            ),
            freshness_at=freshness_at,
            observed_at=observed_at,
        )
    except ValidationError as exc:
        raise ApprovalGateError(
            "freshness observation이 유효하지 않습니다.", reason=failure_reason
        ) from exc


def _snapshot_freshness_observation(
    snapshot: ProfileSnapshot,
) -> FreshnessObservation:
    return FreshnessObservation(
        freshness_status=snapshot.freshness_status,
        freshness_at=snapshot.freshness_at,
        observed_at=snapshot.observed_at,
    )


def _freshness_is_acceptable(
    observation: FreshnessObservation,
    max_age_minutes: float,
) -> bool:
    if (
        observation.freshness_status is FreshnessMeasurementStatus.UNAVAILABLE
        or observation.freshness_at is None
    ):
        return False
    return observation.observed_at - observation.freshness_at < timedelta(
        minutes=max_age_minutes
    )


def _freshness_matches_binding(
    observation: FreshnessObservation,
    binding: FreshnessRecoveryBinding,
) -> bool:
    return (
        observation.freshness_at == binding.expected_after_freshness_at
        and _freshness_is_acceptable(observation, binding.max_age_minutes)
    )
