"""결측 급증 탐지 결과와 조치 초안이 AI 입력의 근거와 수치로 연결되는지 검증한다."""

from datetime import UTC, datetime

import pytest

from hmda_reliability.reliability import (
    DetectionRequest,
    FreshnessMeasurementStatus,
    ProfileSnapshot,
    RemediationDraftRequest,
    create_remediation_draft,
    detect_basic_incidents,
)
from hmda_reliability.reliability_ai import AgenticReviewInput
from hmda_reliability.reliability_ai.contracts import NullSpikeFacts


@pytest.mark.integration
def test_detector_evidence_identifies_the_null_spike_rule() -> None:
    baseline = ProfileSnapshot(
        snapshot_id="profile-baseline-2025",
        asset_name="raw.hmda_loans",
        partition="2025",
        observed_at=datetime(2026, 8, 27, tzinfo=UTC),
        row_count=100,
        null_rates={"income": 0.01},
        schema_hash="sha256:stable",
        freshness_at=None,
        freshness_status=FreshnessMeasurementStatus.UNAVAILABLE,
    )
    current = baseline.model_copy(
        update={"snapshot_id": "profile-current-2025", "null_rates": {"income": 0.21}}
    )

    (detection,) = detect_basic_incidents(
        DetectionRequest(baseline=baseline, current=current)
    )
    assert detection.evidence.payload["rule"] == "null_spike"
    draft = create_remediation_draft(
        RemediationDraftRequest(
            incident=detection.incident,
            evidence=detection.evidence,
        )
    )
    review_input = AgenticReviewInput(
        incident=detection.incident,
        evidence=(detection.evidence,),
        draft=draft,
        project_revision="detection-integration",
    )

    assert review_input.draft.evidence_refs == [detection.evidence.evidence_id]
    assert review_input.target_column == "income"
    assert review_input.deterministic_facts == NullSpikeFacts(
        baseline_null_rate=0.01,
        current_null_rate=0.21,
        delta=0.21 - 0.01,
        threshold=0.10,
    )
