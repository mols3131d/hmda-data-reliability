"""외부 승인된 테이블 스키마 복구 실행 및 검증 모듈."""

from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb
from pydantic import ValidationError

from hmda_reliability.data_platform.duckdb import (
    DuckDBConnectionManager,
    DuckDBMutationLockError,
    database_mutation_lock,
)
from hmda_reliability.data_platform.sql import qualify_table_name, quote_string_literal
from hmda_reliability.logger import get_logger
from hmda_reliability.reliability.assessment.profiling import (
    create_profile_snapshot,
    create_table_state_identity,
)
from hmda_reliability.reliability.errors import (
    ApprovalGateError,
    ApprovalGateReason,
    ProfileSnapshotError,
    SchemaRecoveryValidationError,
    TableStateIdentityError,
)
from hmda_reliability.reliability.remediation.recovery.committed_state import (
    committed_state_reader,
    preserve_failure_on_cleanup,
)
from hmda_reliability.reliability.remediation.recovery.profile_scope import (
    ensure_recovery_profile_population,
)
from hmda_reliability.reliability.remediation.recovery.schema_candidate import (
    stage_approved_schema_recovery_candidate,
)
from hmda_reliability.reliability.remediation.recovery.schema_request import (
    ApprovedSchemaRecoveryRequest,
)
from hmda_reliability.reliability.remediation.recovery.schema_result import (
    SchemaRecoveryValidationResult,
)

_LOGGER = get_logger(__name__)


def execute_approved_schema_recovery(
    request: ApprovedSchemaRecoveryRequest,
) -> SchemaRecoveryValidationResult:
    """후보를 먼저 격리하고, 대상 잠금 안에서 상태 확인부터 연결 종료까지 마친다."""
    request = _ensure_approved_schema_recovery(request)
    proposal = request.proposal
    completed_result = None
    try:
        with preserve_failure_on_cleanup(TemporaryDirectory()) as temporary_directory:
            staged_candidate = stage_approved_schema_recovery_candidate(
                candidate_database_path=request.candidate_database_path,
                approved_candidate_state=proposal.candidate_state,
                staging_directory=Path(temporary_directory),
            )
            with (
                database_mutation_lock(request.target_database_path),
                preserve_failure_on_cleanup(
                    DuckDBConnectionManager(request.target_database_path)
                ) as connection,
            ):
                completed_result = _restore_or_resume(
                    connection, request, staged_candidate.artifact_path
                )
        return completed_result
    except (
        OSError,
        DuckDBMutationLockError,
        duckdb.Error,
        TableStateIdentityError,
    ) as exc:
        if completed_result is not None:
            raise SchemaRecoveryValidationError(
                "schema recovery 완료 후 resource 정리에 실패했습니다.",
                failure_stage=(
                    "after_target_mutation"
                    if completed_result.mutation_state == "table_replaced"
                    else "replay_verification"
                ),
                mutation_state=completed_result.mutation_state,
                reconciliation_action="resume_verification",
                context={
                    "table_name": proposal.table_name,
                    "actual_state": completed_result.actual_state.model_dump(
                        mode="json"
                    ),
                    "mutation_state": completed_result.mutation_state,
                    "cleanup_error": str(exc),
                },
            ) from exc
        if isinstance(exc, OSError):
            raise
        if isinstance(exc, DuckDBMutationLockError):
            raise SchemaRecoveryValidationError(
                "schema recovery target mutation lock을 획득할 수 없습니다.",
                failure_stage="before_target_mutation",
                reconciliation_action="retry_same_approval",
                context={"target_database_path": str(request.target_database_path)},
            ) from exc
        raise SchemaRecoveryValidationError(
            "schema recovery target state를 검증할 수 없습니다.",
            failure_stage="before_target_mutation",
            reconciliation_action="request_new_validation_and_approval",
            context={"table_name": proposal.table_name},
        ) from exc


def _ensure_approved_schema_recovery(
    request: ApprovedSchemaRecoveryRequest,
) -> ApprovedSchemaRecoveryRequest:
    try:
        return ApprovedSchemaRecoveryRequest.model_validate(
            request.model_dump(warnings=False)
        )
    except ValidationError as exc:
        raise ApprovalGateError(
            "schema recovery approval 또는 proposal contract가 일치하지 않습니다.",
            reason=ApprovalGateReason.INCOMPLETE_APPROVAL,
        ) from exc


def _restore_or_resume(
    connection: duckdb.DuckDBPyConnection,
    request: ApprovedSchemaRecoveryRequest,
    artifact: Path,
) -> SchemaRecoveryValidationResult:
    proposal = request.proposal
    current = create_table_state_identity(connection, proposal.table_name)
    if current == proposal.expected_after_state:
        ensure_recovery_profile_population(connection, request.profile_request)
        try:
            snapshot = create_profile_snapshot(connection, request.profile_request)
        except (ProfileSnapshotError, duckdb.Error) as exc:
            raise SchemaRecoveryValidationError(
                "schema recovery target state를 검증할 수 없습니다.",
                failure_stage="replay_verification",
                mutation_state="already_restored",
                reconciliation_action="resume_verification",
                context={
                    "table_name": proposal.table_name,
                    "actual_state": current.model_dump(mode="json"),
                    "profile_error": str(exc),
                },
            ) from exc
        return SchemaRecoveryValidationResult(
            approval_id=request.approval.approval_id,
            incident_id=request.approval.incident_id,
            table_name=proposal.table_name,
            profile_snapshot=snapshot,
            approved_before_state=proposal.approved_before_state,
            expected_after_state=proposal.expected_after_state,
            actual_state=current,
            mutation_state="already_restored",
            reconciliation_action="resume_verification",
            validation_passed=True,
            executed_actions=("rerun_profile_snapshot",),
        )
    if current != proposal.approved_before_state:
        raise SchemaRecoveryValidationError(
            "schema recovery target이 approved before/after state와 "
            "다른 diverged state입니다.",
            failure_stage="before_target_mutation",
            reconciliation_action="request_new_validation_and_approval",
            context={
                "current_state": current.model_dump(mode="json"),
                "approved_before_state": proposal.approved_before_state.model_dump(
                    mode="json"
                ),
                "expected_after_state": proposal.expected_after_state.model_dump(
                    mode="json"
                ),
            },
        )
    return _replace_table(connection, request, artifact)


def _replace_table(
    connection: duckdb.DuckDBPyConnection,
    request: ApprovedSchemaRecoveryRequest,
    staged_artifact_path: Path,
) -> SchemaRecoveryValidationResult:
    """트랜잭션 내에서 대상 테이블을 Parquet으로부터 원자적으로 교체하고 검증한다."""
    proposal = request.proposal
    connection.execute("BEGIN TRANSACTION")
    try:
        ensure_recovery_profile_population(
            connection, request.profile_request, artifact_path=staged_artifact_path
        )
        connection.execute(
            f"CREATE OR REPLACE TABLE {qualify_table_name(proposal.table_name)} AS "
            f"SELECT * FROM read_parquet("
            f"{quote_string_literal(staged_artifact_path.as_posix())})"
        )
        actual_state = create_table_state_identity(connection, proposal.table_name)
        if actual_state != proposal.expected_after_state:
            raise SchemaRecoveryValidationError(
                "schema recovery replacement state가 expected after state와 다릅니다.",
                failure_stage="in_target_transaction",
                mutation_state="rolled_back",
                reconciliation_action="retry_same_approval",
                context={
                    "actual_state": actual_state.model_dump(mode="json"),
                    "expected_after_state": proposal.expected_after_state.model_dump(
                        mode="json"
                    ),
                },
            )
        profile_snapshot = create_profile_snapshot(connection, request.profile_request)
    except (SchemaRecoveryValidationError, ApprovalGateError):
        connection.execute("ROLLBACK")
        raise
    except (duckdb.Error, ProfileSnapshotError, TableStateIdentityError) as exc:
        connection.execute("ROLLBACK")
        raise SchemaRecoveryValidationError(
            "schema recovery transaction을 완료할 수 없습니다.",
            failure_stage="in_target_transaction",
            mutation_state="rolled_back",
            reconciliation_action="retry_same_approval",
            context={"table_name": proposal.table_name},
        ) from exc

    try:
        connection.execute("COMMIT")
    except duckdb.Error as exc:
        # 커밋 여부를 재확인한다. 남은 트랜잭션은 연결 종료 시 폐기한다.
        raise _commit_failure(connection, request) from exc

    _LOGGER.info(
        "schema recovery table 교체 완료",
        extra={
            "table_name": proposal.table_name,
            "approval_id": request.approval.approval_id,
            "incident_id": request.approval.incident_id,
        },
    )
    return SchemaRecoveryValidationResult(
        approval_id=request.approval.approval_id,
        incident_id=request.approval.incident_id,
        table_name=proposal.table_name,
        profile_snapshot=profile_snapshot,
        approved_before_state=proposal.approved_before_state,
        expected_after_state=proposal.expected_after_state,
        actual_state=actual_state,
        mutation_state="table_replaced",
        reconciliation_action="replace_table",
        validation_passed=True,
        executed_actions=("replace_table", "rerun_profile_snapshot"),
    )


def _commit_failure(
    connection: duckdb.DuckDBPyConnection, request: ApprovedSchemaRecoveryRequest
) -> SchemaRecoveryValidationError:
    """대상 잠금을 보유한 채 별도 연결에서 커밋된 테이블만 읽는다."""
    proposal = request.proposal
    context: dict[str, object] = {"table_name": proposal.table_name}
    try:
        with committed_state_reader(connection, request.target_database_path) as reader:
            actual = create_table_state_identity(reader, proposal.table_name)
        context["actual_state"] = actual.model_dump(mode="json")
    except (duckdb.Error, TableStateIdentityError) as exc:
        actual = None
        context["state_error"] = str(exc)

    message = "schema recovery transaction을 완료할 수 없습니다."
    if actual == proposal.expected_after_state:
        return SchemaRecoveryValidationError(
            message,
            failure_stage="after_target_mutation",
            mutation_state="table_replaced",
            reconciliation_action="resume_verification",
            context=context,
        )
    if actual == proposal.approved_before_state:
        return SchemaRecoveryValidationError(
            message,
            failure_stage="in_target_transaction",
            mutation_state="rolled_back",
            reconciliation_action="retry_same_approval",
            context=context,
        )
    context["target_state"] = "unavailable" if actual is None else "diverged"
    return SchemaRecoveryValidationError(
        message,
        failure_stage="in_target_transaction",
        mutation_state="not_reported",
        reconciliation_action="request_new_validation_and_approval",
        context=context,
    )
