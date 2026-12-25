"""초기 조사 입력과 프롬프트를 확인할 수 없을 때 모델 호출을 차단한다."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from hmda_reliability.reliability.contracts import Evidence, EvidenceSource
from hmda_reliability.reliability_ai import (
    AgenticReviewInput,
    ReliabilityAISettings,
    investigate_incident,
)
from hmda_reliability.runtime_ai.provider import OpenAICompatibleAdapter

from .conftest import NullSpikeReviewMaterial
from .investigation_support import (
    ScriptedTransport,
    investigation_settings,
)


@pytest.mark.integration
def test_unavailable_native_prompt_never_invokes_provider(
    null_spike_review_material: NullSpikeReviewMaterial,
    tmp_path: Path,
    prompt_client: MagicMock,
) -> None:
    prompt_client.get_prompt.side_effect = RuntimeError("private remote failure")
    material = null_spike_review_material
    transport = ScriptedTransport([])
    result = investigate_incident(
        AgenticReviewInput(
            incident=material.detection.incident,
            evidence=(material.detection.evidence,),
            draft=material.draft,
            project_revision="prompt-failure",
        ),
        settings=investigation_settings(),
        provider=OpenAICompatibleAdapter(investigation_settings(), transport=transport),
        artifact_root=tmp_path,
    )
    assert result.status == "error"
    assert result.failure_code == "prompt_unavailable"
    assert transport.requests == []


@pytest.mark.integration
def test_oversized_context_is_retained_as_error_before_prompt_or_provider(
    null_spike_review_material: NullSpikeReviewMaterial,
    tmp_path: Path,
    prompt_client: MagicMock,
) -> None:
    material = null_spike_review_material
    evidence = (
        material.detection.evidence,
        *(
            Evidence(
                evidence_id=f"metadata-{index}",
                source=EvidenceSource.TABLE_METADATA,
                asset_name=material.detection.incident.asset_name,
                partition=material.detection.incident.partition,
                observed_at=material.detection.evidence.observed_at,
                summary="관" * 1024,
                payload={
                    "columns": [f"field-{column}-" + "x" * 90 for column in range(30)]
                },
            )
            for index in range(7)
        ),
    )
    refs = [item.evidence_id for item in evidence]
    transport = ScriptedTransport([])
    result = investigate_incident(
        AgenticReviewInput(
            incident=material.detection.incident.model_copy(
                update={"evidence_refs": refs}
            ),
            evidence=evidence,
            draft=material.draft.model_copy(update={"evidence_refs": refs}),
            project_revision="oversized-context-regression",
        ),
        settings=investigation_settings(),
        provider=OpenAICompatibleAdapter(investigation_settings(), transport=transport),
        artifact_root=tmp_path,
    )

    assert result.status == "error"
    assert result.failure_code == "context_too_large"
    assert result.manifest_path is not None
    assert result.response_paths == ()
    assert transport.requests == []
    prompt_client.get_prompt.assert_not_called()


@pytest.mark.integration
@pytest.mark.usefixtures("native_prompt_client")
def test_oversized_prompt_is_rejected_before_provider_call(
    null_spike_review_material: NullSpikeReviewMaterial, tmp_path: Path
) -> None:
    material = null_spike_review_material
    transport = ScriptedTransport([])
    result = investigate_incident(
        AgenticReviewInput(
            incident=material.detection.incident,
            evidence=(material.detection.evidence,),
            draft=material.draft,
            project_revision="limit-regression",
        ),
        settings=investigation_settings(),
        ai_settings=ReliabilityAISettings(max_prompt_bytes=1),
        provider=OpenAICompatibleAdapter(investigation_settings(), transport=transport),
        artifact_root=tmp_path,
    )
    assert result.status == "error"
    assert result.failure_code == "prompt_too_large"
    assert transport.requests == []


@pytest.mark.integration
def test_oversized_evidence_facts_return_context_failure_manifest(
    null_spike_review_material: NullSpikeReviewMaterial,
    tmp_path: Path,
    prompt_client: MagicMock,
) -> None:
    material = null_spike_review_material
    payload: dict[str, object] = {
        key: [f"asset-{index:02d}-" + "x" * 21 for index in range(31)]
        for key in ("related_assets", "upstream_assets", "downstream_assets")
    }
    payload["lineage"] = [{"from": "u" * 24, "to": "d" * 24} for _ in range(15)]
    assert all(
        len(json.dumps(value, separators=(",", ":")).encode()) <= 1024
        for value in payload.values()
    )
    assert len(json.dumps(payload, separators=(",", ":")).encode()) > 4096
    evidence = (
        material.detection.evidence,
        Evidence(
            evidence_id="large-catalog",
            source=EvidenceSource.CATALOG,
            asset_name=material.detection.incident.asset_name,
            partition=material.detection.incident.partition,
            observed_at=material.detection.evidence.observed_at,
            summary="Catalog metadata",
            payload=payload,
        ),
    )
    refs = [item.evidence_id for item in evidence]
    transport = ScriptedTransport([])
    result = investigate_incident(
        AgenticReviewInput(
            incident=material.detection.incident.model_copy(
                update={"evidence_refs": refs}
            ),
            evidence=evidence,
            draft=material.draft.model_copy(update={"evidence_refs": refs}),
            project_revision="oversized-evidence-regression",
        ),
        settings=investigation_settings(),
        provider=OpenAICompatibleAdapter(investigation_settings(), transport=transport),
        artifact_root=tmp_path,
    )
    assert result.status == "error"
    assert result.failure_code == "context_too_large"
    assert result.manifest_path is not None
    assert result.response_paths == ()
    assert transport.requests == []
    prompt_client.get_prompt.assert_not_called()


@pytest.mark.integration
def test_unprojectable_context_identity_returns_failure_manifest(
    null_spike_review_material: NullSpikeReviewMaterial,
    tmp_path: Path,
    prompt_client: MagicMock,
) -> None:
    material = null_spike_review_material
    contextual = material.detection.evidence.model_copy(
        update={"evidence_id": "long-identity", "asset_name": "x" * 257}
    )
    refs = [material.detection.evidence.evidence_id, contextual.evidence_id]
    transport = ScriptedTransport([])
    result = investigate_incident(
        AgenticReviewInput(
            incident=material.detection.incident.model_copy(
                update={"evidence_refs": refs}
            ),
            evidence=(material.detection.evidence, contextual),
            draft=material.draft.model_copy(update={"evidence_refs": refs}),
            project_revision="context-identity-regression",
        ),
        settings=investigation_settings(),
        provider=OpenAICompatibleAdapter(investigation_settings(), transport=transport),
        artifact_root=tmp_path,
    )
    assert result.status == "error"
    assert result.failure_code == "invalid_review_context"
    assert result.manifest_path is not None
    assert result.response_paths == ()
    assert transport.requests == []
    prompt_client.get_prompt.assert_not_called()
