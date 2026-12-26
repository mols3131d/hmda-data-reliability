"""백필 평가에서 복구 실패를 분류하고 현재 산출물을 확인한다."""

from __future__ import annotations

from typing import TYPE_CHECKING, NamedTuple

from hmda_reliability.data_platform.artifacts import (
    ArtifactProjectionLockError,
    ArtifactProjectionReadError,
    artifact_projection_id,
    artifact_projection_lock,
)

if TYPE_CHECKING:
    from hmda_reliability.data_operations import DataOperationRequest
    from hmda_reliability.reliability.errors import (
        ApprovalGateError,
        BackfillValidationError,
    )


class RecoveryFailure(NamedTuple):
    case_name: str
    failure_stage: str
    reconciliation_action: str | None


def backfill_failure_stage(exc: ApprovalGateError | BackfillValidationError) -> str:
    state = getattr(exc, "mutation_state", None)
    if state == "not_reported":
        return "mutation_outcome_unknown"
    if state in {"partition_changed", "diverged_after_profile_failure"}:
        return "after_partition_mutation"
    return "before_target_mutation"


def classify_recovery_failure(
    exc: ApprovalGateError | BackfillValidationError, *, replay: bool = False
) -> RecoveryFailure:
    # 재실행 자체가 쓰기 전에 막혀도 첫 복구의 변경은 남아 있다.
    stage = "after_partition_mutation" if replay else backfill_failure_stage(exc)
    case_name = _failure_case_name(str(exc))
    if case_name in {"stale_target", "diverged_target"}:
        action = "request_new_validation_and_approval"
    else:
        action = getattr(exc, "reconciliation_action", None)
        if (
            stage == "after_partition_mutation"
            and action != "request_new_validation_and_approval"
        ):
            action = "resume_verification"

    return RecoveryFailure("replay_failure" if replay else case_name, stage, action)


def _failure_case_name(message: str) -> str:
    if "candidate content" in message:
        return "invalid_candidate"
    if "diverged state" in message:
        return "diverged_target"
    if "새 validation과 approval" in message:
        return "stale_target"
    if "필요한 action" in message or "승인되지 않은" in message:
        return "incomplete_approval"
    return "recovery_failure"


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
