"""Evaluation report 생성 테스트."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

import hmda_reliability.reliability as reliability
import hmda_reliability.reliability.evaluation as reliability_evaluation
from hmda_reliability.reliability import (
    EvaluationCaseResult,
    build_evaluation_report,
    build_recovery_evaluation_case,
    render_evaluation_report_markdown,
    write_evaluation_report,
)


@pytest.mark.unit
def test_schema_recovery_public_api_is_exported() -> None:
    """Schema recovery와 evaluator는 package public surface에서 import된다."""

    expected_reliability_exports = {
        "ApprovedSchemaRecoveryRequest",
        "SchemaDriftVerticalSliceResult",
        "SchemaRecoveryApproval",
        "SchemaRecoveryCandidateEvidence",
        "SchemaRecoveryProposal",
        "SchemaRecoveryValidationResult",
        "StagedSchemaRecoveryCandidate",
        "TableStateIdentity",
        "create_table_state_identity",
        "evaluate_schema_drift_vertical_slice",
        "execute_approved_schema_recovery",
        "preflight_schema_recovery_candidate",
        "stage_approved_schema_recovery_candidate",
    }
    expected_evaluation_exports = {
        "SchemaDriftVerticalSliceResult",
        "evaluate_schema_drift_vertical_slice",
    }

    assert all(hasattr(reliability, name) for name in expected_reliability_exports)
    assert all(
        hasattr(reliability_evaluation, name) for name in expected_evaluation_exports
    )


@pytest.mark.unit
def test_schema_recovery_cases_use_generic_report_aggregation() -> None:
    """Schema-specific mutation evidence는 generic case/report contract를 재사용한다."""

    report = build_evaluation_report(
        [
            EvaluationCaseResult(
                case_name="schema_drift",
                expected_incident_types=["schema_drift"],
                detected_incident_types=["schema_drift"],
                required_actions=["compare_schema_contract"],
                remediation_actions=["compare_schema_contract"],
                evidence_refs=["schema:sha256:drifted"],
            ),
            EvaluationCaseResult(
                case_name="schema_recovery",
                expected_incident_types=[],
                detected_incident_types=[],
                target_mutated=True,
                reconciliation_action="resume_verification",
                evidence_refs=["schema:sha256:clean"],
                artifact_projection_ids=["sha256:target-dbt"],
            ),
        ],
        generated_at=datetime(2026, 8, 16, 0, 0, tzinfo=UTC),
    )

    rendered = render_evaluation_report_markdown(report)

    assert report.total_cases == 2
    assert report.detection_passed_cases == 2
    assert report.action_passed_cases == 2
    assert (
        "| schema_recovery | - | - | PASS | PASS | YES | - | "
        "resume_verification | schema:sha256:clean | sha256:target-dbt |"
    ) in rendered


@pytest.mark.unit
def test_evaluation_report_calculates_case_success_rates() -> None:
    """normal/incident case 성공률을 계산한다."""
    report = build_evaluation_report(
        [
            EvaluationCaseResult(
                case_name="normal_partition",
                expected_incident_types=[],
                detected_incident_types=[],
            ),
            EvaluationCaseResult(
                case_name="row_count_drop",
                expected_incident_types=["volume_drop"],
                detected_incident_types=["volume_drop"],
                required_actions=["prepare_partition_backfill"],
                remediation_actions=[
                    "validate_source_partition",
                    "prepare_partition_backfill",
                ],
                evidence_refs=["ev_volume_drop"],
            ),
            EvaluationCaseResult(
                case_name="null_spike",
                expected_incident_types=["null_spike"],
                detected_incident_types=[],
                required_actions=["add_dbt_not_null_test"],
                remediation_actions=[],
            ),
        ],
        generated_at=datetime(2026, 6, 10, 0, 0, tzinfo=UTC),
    )

    assert report.total_cases == 3
    assert report.detection_passed_cases == 2
    assert report.action_passed_cases == 2
    assert report.detection_success_rate == 2 / 3
    assert report.action_success_rate == 2 / 3


@pytest.mark.unit
def test_evaluation_report_requires_all_expected_incidents_and_actions() -> None:
    missing_incident = EvaluationCaseResult(
        case_name="missing_incident",
        expected_incident_types=["volume_drop", "null_spike"],
        detected_incident_types=["volume_drop"],
        required_actions=["validate_source_partition", "prepare_partition_backfill"],
        remediation_actions=["validate_source_partition", "prepare_partition_backfill"],
    )
    missing_action = EvaluationCaseResult(
        case_name="missing_action",
        expected_incident_types=["volume_drop", "null_spike"],
        detected_incident_types=["volume_drop", "null_spike"],
        required_actions=["validate_source_partition", "prepare_partition_backfill"],
        remediation_actions=["validate_source_partition"],
    )
    complete = EvaluationCaseResult(
        case_name="complete",
        expected_incident_types=["volume_drop", "null_spike"],
        detected_incident_types=["volume_drop", "null_spike"],
        required_actions=["validate_source_partition", "prepare_partition_backfill"],
        remediation_actions=["validate_source_partition", "prepare_partition_backfill"],
    )

    assert not missing_incident.detection_passed
    assert missing_incident.action_passed
    assert missing_action.detection_passed
    assert not missing_action.action_passed
    assert complete.detection_passed
    assert complete.action_passed

    report = build_evaluation_report(
        [missing_incident, missing_action, complete],
        generated_at=datetime(2026, 6, 10, 0, 0, tzinfo=UTC),
    )
    rendered = render_evaluation_report_markdown(report)

    assert report.total_cases == 3
    assert report.detection_passed_cases == 2
    assert report.action_passed_cases == 2
    assert report.detection_success_rate == 2 / 3
    assert report.action_success_rate == 2 / 3
    assert (
        "| missing_incident | volume_drop, null_spike | volume_drop | FAIL | PASS | "
        "- | - | - | - | - |"
    ) in rendered
    assert (
        "| missing_action | volume_drop, null_spike | volume_drop, null_spike | "
        "PASS | FAIL | - | - | - | - | - |"
    ) in rendered
    assert (
        "| complete | volume_drop, null_spike | volume_drop, null_spike | "
        "PASS | PASS | - | - | - | - | - |"
    ) in rendered


@pytest.mark.unit
def test_evaluation_report_handles_empty_case_list() -> None:
    report = build_evaluation_report(
        [],
        generated_at=datetime(2026, 6, 10, 0, 0, tzinfo=UTC),
    )

    assert report.total_cases == 0
    assert report.detection_passed_cases == 0
    assert report.action_passed_cases == 0
    assert report.detection_success_rate == 0.0
    assert report.action_success_rate == 0.0


@pytest.mark.component
def test_write_evaluation_report_creates_markdown(tmp_path: Path) -> None:
    """evaluation_report.md에 case별 기대/실제 결과를 표시한다."""
    output_path = tmp_path / "evaluation_report.md"
    report = build_evaluation_report(
        [
            EvaluationCaseResult(
                case_name="schema_drift",
                expected_incident_types=["schema_drift"],
                detected_incident_types=["schema_drift"],
                required_actions=["validate_schema_hash"],
                remediation_actions=["validate_schema_hash"],
                evidence_refs=["ev_schema_drift"],
            )
        ],
        generated_at=datetime(2026, 6, 10, 0, 0, tzinfo=UTC),
    )

    written_path = write_evaluation_report(report, output_path)
    content = written_path.read_text(encoding="utf-8")

    assert written_path == output_path
    assert content == render_evaluation_report_markdown(report)
    assert "# Pipeline Evaluation Report" in content
    assert (
        "| schema_drift | schema_drift | schema_drift | PASS | PASS | "
        "- | - | - | ev_schema_drift | - |"
    ) in content


@pytest.mark.unit
def test_recovery_safety_cases_preserve_mutation_and_artifact_evidence() -> None:
    """Pre/post mutation failure를 artifact projection과 함께 구분한다."""

    pre_mutation = build_recovery_evaluation_case(
        case_name="stale_target",
        expected_incident_types=["volume_drop"],
        detected_incident_types=["volume_drop"],
        failure_stage="before_target_mutation",
        evidence_refs=["stale-target"],
        artifact_projection_ids=["sha256:last-known-good"],
    )
    post_mutation = build_recovery_evaluation_case(
        case_name="recovery_dbt_failure",
        expected_incident_types=["volume_drop"],
        detected_incident_types=["volume_drop"],
        failure_stage="after_partition_mutation",
        evidence_refs=["dbt-failure"],
        artifact_projection_ids=[
            "sha256:last-known-good",
            "sha256:failed-run",
        ],
    )

    assert not pre_mutation.target_mutated
    assert not pre_mutation.action_passed
    assert pre_mutation.failure_stage == "before_target_mutation"
    assert post_mutation.target_mutated
    assert not post_mutation.action_passed
    assert post_mutation.artifact_projection_ids == [
        "sha256:last-known-good",
        "sha256:failed-run",
    ]
