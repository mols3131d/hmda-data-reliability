"""백필 오류 문구가 변경 상태나 평가의 후속 조치를 덮어쓰지 않도록 검증한다."""

import pytest

from hmda_reliability.incident_evaluation._recovery_failure import (
    classify_recovery_failure,
)
from hmda_reliability.reliability.errors import (
    ApprovalGateError,
    ApprovalGateReason,
    BackfillValidationError,
)

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("state", "action", "expected_stage"),
    [
        (None, None, "before_target_mutation"),
        (
            "not_reported",
            "request_new_validation_and_approval",
            "mutation_outcome_unknown",
        ),
        ("partition_changed", "resume_verification", "after_partition_mutation"),
        (
            "diverged_after_profile_failure",
            "request_new_validation_and_approval",
            "after_partition_mutation",
        ),
    ],
)
def test_backfill_state_and_action_survive_misleading_text(
    state: str | None, action: str | None, expected_stage: str
) -> None:
    exc = BackfillValidationError(
        "diverged state", mutation_state=state, reconciliation_action=action
    )

    failure = classify_recovery_failure(exc)

    assert failure.case_name == "recovery_failure"
    assert failure.failure_stage == expected_stage
    assert failure.reconciliation_action == action


def test_replay_preserves_first_commit_and_explicit_reapproval() -> None:
    exc = BackfillValidationError(
        "candidate content",
        mutation_state="not_reported",
        reconciliation_action="request_new_validation_and_approval",
    )

    failure = classify_recovery_failure(exc, replay=True)

    assert failure.case_name == "replay_failure"
    assert failure.failure_stage == "after_partition_mutation"
    assert failure.reconciliation_action == "request_new_validation_and_approval"


def test_unclassified_approval_error_does_not_infer_reason_from_text() -> None:
    failure = classify_recovery_failure(ApprovalGateError("새 validation과 approval"))

    assert failure.case_name == "recovery_failure"
    assert failure.failure_stage == "before_target_mutation"
    assert failure.reconciliation_action is None


@pytest.mark.parametrize("message", ["다른 설명", "candidate content"])
@pytest.mark.parametrize(
    ("reason", "case_name", "action"),
    [
        (ApprovalGateReason.INVALID_CANDIDATE, "invalid_candidate", None),
        (ApprovalGateReason.INCOMPLETE_APPROVAL, "incomplete_approval", None),
        (
            ApprovalGateReason.STALE_TARGET,
            "stale_target",
            "request_new_validation_and_approval",
        ),
        (
            ApprovalGateReason.DIVERGED_TARGET,
            "diverged_target",
            "request_new_validation_and_approval",
        ),
        (ApprovalGateReason.PROFILE_POPULATION_MISMATCH, "recovery_failure", None),
    ],
)
def test_approval_reason_is_independent_of_wording(
    reason: ApprovalGateReason, case_name: str, action: str | None, message: str
) -> None:
    failure = classify_recovery_failure(ApprovalGateError(message, reason=reason))

    assert failure.case_name == case_name
    assert failure.failure_stage == "before_target_mutation"
    assert failure.reconciliation_action == action
