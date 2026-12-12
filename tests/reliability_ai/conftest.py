"""신뢰성 AI 테스트 픽스처 모듈."""

from __future__ import annotations

from datetime import UTC, datetime
from importlib.resources import files
from typing import NamedTuple
from unittest.mock import MagicMock

import pytest
from langfuse.api.prompts.types.prompt import Prompt_Chat
from langfuse.model import ChatPromptClient

from hmda_reliability.reliability import (
    DetectionResult,
    Evidence,
    EvidenceSource,
    Incident,
    IncidentSeverity,
    IncidentStatus,
    RemediationDraft,
)


class NullSpikeReviewMaterial(NamedTuple):
    detection: DetectionResult
    draft: RemediationDraft


@pytest.fixture
def prompt_client(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    from hmda_reliability.reliability_ai.investigation import service

    client = MagicMock()
    monkeypatch.setattr(service, "get_client", lambda: client)
    return client


@pytest.fixture
def native_prompt_client(prompt_client: MagicMock) -> MagicMock:
    resources = files("hmda_reliability.reliability_ai.prompt")
    system = "\n\n".join(
        resources.joinpath(path).read_text(encoding="utf-8")
        for path in (
            "investigation.md",
            "guidance/numeric_fidelity.md",
            "guidance/evidence_review.md",
            "policies/language.md",
            "policies/advisory.md",
        )
    )
    native = ChatPromptClient(
        Prompt_Chat(
            name="hmda-reliability-ai/investigation",
            version=7,
            prompt=[
                {"role": "system", "content": system},
                {"role": "user", "content": "{{canonical_input}}"},
                {"type": "placeholder", "name": "history"},
            ],
            config={},
            labels=["production"],
            tags=[],
        )
    )
    prompt_client.get_prompt.return_value = native
    prompt_client.start_observation.return_value.trace_id = "a" * 32
    prompt_client.start_observation.return_value.id = "b" * 16
    return prompt_client


@pytest.fixture
def null_spike_review_material() -> NullSpikeReviewMaterial:
    evidence = Evidence(
        evidence_id="income-profile",
        source=EvidenceSource.PROFILE,
        asset_name="raw.hmda_loans",
        partition="2025",
        observed_at=datetime(2026, 8, 27, tzinfo=UTC),
        summary="income 결측률 급증",
        payload={
            "rule": "null_spike",
            "snapshot_id": "profile-current-2025",
            "column": "income",
            "baseline_null_rate": 0.01,
            "current_null_rate": 0.21,
            "delta": 0.21 - 0.01,
            "threshold": 0.10,
        },
    )
    incident = Incident(
        incident_id="income-null-spike",
        asset_name=evidence.asset_name,
        partition=evidence.partition,
        incident_type="null_spike",
        severity=IncidentSeverity.MEDIUM,
        status=IncidentStatus.DETECTED,
        owner="data-platform",
        evidence_refs=[evidence.evidence_id],
    )
    draft = RemediationDraft(
        incident_id=incident.incident_id,
        incident_type=incident.incident_type,
        asset_name=incident.asset_name,
        partition=incident.partition,
        rca_summary="income 결측률 변화 확인 필요",
        evidence_refs=[evidence.evidence_id],
        recommended_actions=["inspect_source_columns"],
        requires_approval=False,
    )
    return NullSpikeReviewMaterial(
        detection=DetectionResult(incident=incident, evidence=evidence), draft=draft
    )
