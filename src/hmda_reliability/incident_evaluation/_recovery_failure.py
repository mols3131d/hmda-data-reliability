"""백필 평가에서 복구 실패를 분류하고 현재 산출물을 확인한다."""

from __future__ import annotations

from typing import TYPE_CHECKING, NamedTuple

from hmda_reliability.data_platform.artifacts import (
    ArtifactProjectionLockError,
    ArtifactProjectionReadError,
    artifact_projection_id,
    artifact_projection_lock,
)
from hmda_reliability.reliability.errors import (
    ApprovalGateError,
    ApprovalGateReason,
    BackfillValidationError,
)

if TYPE_CHECKING:
    from hmda_reliability.data_operations import DataOperationRequest


class RecoveryFailure(NamedTuple):
    case_name: str
    failure_stage: str
    reconciliation_action: str | None


def backfill_failure_stage(exc: ApprovalGateError | BackfillValidationError) -> str:
    state = exc.mutation_state if isinstance(exc, BackfillValidationError) else None
    if state == "not_reported":
        return "mutation_outcome_unknown"
    if state in {"partition_changed", "diverged_after_profile_failure"}:
        return "after_partition_mutation"
    return "before_target_mutation"


def classify_recovery_failure(
    exc: ApprovalGateError | BackfillValidationError,
    *,
    replay: bool = False,
    freshness: bool = False,
) -> RecoveryFailure:
    # 재실행 자체가 쓰기 전에 막혀도 첫 복구의 변경은 남아 있다.
    stage = "after_partition_mutation" if replay else backfill_failure_stage(exc)
    case_name = "recovery_failure"
    action: str | None = None
    if isinstance(exc, BackfillValidationError):
        action = exc.reconciliation_action
    elif exc.reason in (
        ApprovalGateReason.STALE_TARGET,
        ApprovalGateReason.DIVERGED_TARGET,
    ):
        case_name = exc.reason.value
        action = "request_new_validation_and_approval"
    elif exc.reason is ApprovalGateReason.INVALID_CANDIDATE:
        case_name = exc.reason.value
        # 지연 재실행에서는 대상 조회 전에 같은 후보의 유효 시간이 만료될 수 있다.
        if freshness and replay:
            action = "request_new_validation_and_approval"
    elif exc.reason is ApprovalGateReason.INCOMPLETE_APPROVAL:
        case_name = exc.reason.value

    if stage == "after_partition_mutation" and action is None:
        action = "resume_verification"
    return RecoveryFailure("replay_failure" if replay else case_name, stage, action)


def observe_current_projection(
    request: DataOperationRequest,
) -> tuple[list[str], list[str]]:
    try:
        with artifact_projection_lock(
            request.dbt_manifest_path.parent,
            exclusive=False,
        ):
            projection_id = artifact_projection_id(
                request.dbt_manifest_path,
                request.dbt_run_results_path,
            )
    except (ArtifactProjectionLockError, ArtifactProjectionReadError) as exc:
        evidence = [f"failure:{type(exc).__name__}", str(exc)]
        if isinstance(exc, ArtifactProjectionReadError):
            evidence.append(f"artifact:{exc.artifact_path}")
        return [], evidence
    return [projection_id], []
