"""유효하지 않은 응답과 도구 기록을 완료 처리하지 않고 직렬화 가능한 실패를 반환한다."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from hmda_reliability.reliability_ai import (
    AgenticReviewInput,
    investigate_incident,
)
from hmda_reliability.reliability_ai.investigation.tools import ToolRegistry
from hmda_reliability.runtime_ai.contracts import (
    ProviderResponseMetadata,
    ToolCall,
    ToolCallFunction,
    TransportResponse,
)
from hmda_reliability.runtime_ai.provider import OpenAICompatibleAdapter

from .conftest import NullSpikeReviewMaterial
from .investigation_support import (
    EMPTY_REPORT,
    ScriptedTransport,
    investigation_settings,
)


@pytest.mark.parametrize("output_kind", ["arguments", "report"])
@pytest.mark.integration
@pytest.mark.usefixtures("native_prompt_client")
def test_deeply_nested_json_returns_error_with_preserved_response(
    null_spike_review_material: NullSpikeReviewMaterial,
    tmp_path: Path,
    output_kind: str,
) -> None:
    material = null_spike_review_material
    depth = 16000
    nested_json = "[" * depth + "0" + "]" * depth
    assert len(nested_json.encode("utf-8")) < investigation_settings().max_output_bytes
    response = (
        TransportResponse(
            content="",
            tool_calls=(
                ToolCall(
                    id="nested-arguments",
                    function=ToolCallFunction(
                        name="get_incident_evidence", arguments=nested_json
                    ),
                ),
            ),
        )
        if output_kind == "arguments"
        else TransportResponse(content=nested_json)
    )

    result = investigate_incident(
        AgenticReviewInput(
            incident=material.detection.incident,
            evidence=(material.detection.evidence,),
            draft=material.draft,
            project_revision="nested-json-regression",
        ),
        settings=investigation_settings(),
        provider=OpenAICompatibleAdapter(
            investigation_settings(), transport=ScriptedTransport([response])
        ),
        artifact_root=tmp_path,
    )

    assert result.status == "error"
    assert result.failure_code == "invalid_investigation_output"
    assert result.manifest_path is not None
    assert result.response_paths[0].read_text(encoding="utf-8") == response.content


@pytest.mark.parametrize(
    "content",
    [
        "{}",
        '{"error":"unable to investigate"}',
        '{"findings":[],"hypotheses":[]}',
        '{"findings":{},"hypotheses":[],"uncertainties":[]}',
        '{"facts":',
        "not a JSON report",
        "[]",
        '{"facts":{"nested":' + "[" * 300 + "0" + "]" * 300 + "}}",
    ],
)
@pytest.mark.integration
@pytest.mark.usefixtures("native_prompt_client")
def test_invalid_report_returns_json_safe_error_and_evidence(
    null_spike_review_material: NullSpikeReviewMaterial,
    tmp_path: Path,
    content: str,
) -> None:
    material = null_spike_review_material
    result = investigate_incident(
        AgenticReviewInput(
            incident=material.detection.incident,
            evidence=(material.detection.evidence,),
            draft=material.draft,
            project_revision="invalid-report-regression",
        ),
        settings=investigation_settings(),
        provider=OpenAICompatibleAdapter(
            investigation_settings(),
            transport=ScriptedTransport([TransportResponse(content=content)]),
        ),
        artifact_root=tmp_path,
    )
    assert result.status == "error"
    assert result.failure_code == "invalid_investigation_output"
    assert result.facts == {}
    assert result.model_dump(mode="json")["status"] == "error"
    assert result.manifest_path is not None
    assert result.response_paths[0].read_text(encoding="utf-8") == content


@pytest.mark.parametrize("unsafe_field", ["arguments", "result"])
@pytest.mark.integration
@pytest.mark.usefixtures("native_prompt_client")
def test_unserializable_tool_record_preserves_safe_error_and_raw_turns(
    null_spike_review_material: NullSpikeReviewMaterial,
    tmp_path: Path,
    unsafe_field: str,
) -> None:
    material = null_spike_review_material
    nested_json = "[" * 300 + "0" + "]" * 300
    arguments = (
        '{"evidence_id":"example","extra":' + nested_json + "}"
        if unsafe_field == "arguments"
        else "{}"
    )
    call = ToolCall(
        id="unsafe-record",
        function=ToolCallFunction(
            name=(
                "get_incident_evidence"
                if unsafe_field == "arguments"
                else "compare_profiles"
            ),
            arguments=arguments,
        ),
    )
    transport = ScriptedTransport(
        [
            TransportResponse(content="", tool_calls=(call,)),
            TransportResponse(content=EMPTY_REPORT),
        ]
    )
    result = investigate_incident(
        AgenticReviewInput(
            incident=material.detection.incident,
            evidence=(material.detection.evidence,),
            draft=material.draft,
            project_revision="unsafe-tool-record-regression",
        ),
        settings=investigation_settings(),
        provider=OpenAICompatibleAdapter(investigation_settings(), transport=transport),
        tool_registry=ToolRegistry(
            profile_comparison_handler=lambda _: {"nested": json.loads(nested_json)}
        ),
        artifact_root=tmp_path,
    )

    assert result.status == "error"
    assert result.failure_code == "invalid_investigation_output"
    exported = result.model_dump(mode="json")
    assert exported["tool_calls"][0]["call_id"] == "unsafe-record"
    assert exported["tool_calls"][0]["result"]["error"] == "unserializable_tool_record"
    assert result.turns[0].tool_calls[0]["function"]["arguments"] == arguments
    assert result.turns[1].tool_call_id == "unsafe-record"
    assert result.manifest_path is not None
    assert (
        json.loads(result.manifest_path.read_text(encoding="utf-8"))["result"]
        == exported
    )
    assert [path.read_text(encoding="utf-8") for path in result.response_paths] == [
        "",
        EMPTY_REPORT,
    ]


@pytest.mark.parametrize("finish_reason", ["length", "content_filter"])
@pytest.mark.integration
@pytest.mark.usefixtures("native_prompt_client")
def test_known_incomplete_response_retains_raw_without_completion(
    null_spike_review_material: NullSpikeReviewMaterial,
    tmp_path: Path,
    finish_reason: str,
) -> None:
    material = null_spike_review_material
    transport = ScriptedTransport(
        [
            TransportResponse(
                content="{}",
                response_metadata=ProviderResponseMetadata.model_validate(
                    {
                        "finish_reason": finish_reason,
                        "content_state": "text",
                        "content_bytes": 2,
                    }
                ),
            )
        ]
    )
    result = investigate_incident(
        AgenticReviewInput(
            incident=material.detection.incident,
            evidence=(material.detection.evidence,),
            draft=material.draft,
            project_revision="incomplete-provider-regression",
        ),
        settings=investigation_settings(),
        provider=OpenAICompatibleAdapter(investigation_settings(), transport=transport),
        artifact_root=tmp_path,
    )

    assert result.status == "error"
    assert result.failure_code == "incomplete_provider_response"
    assert result.response_paths[0].read_text(encoding="utf-8") == "{}"
    assert len(transport.requests) == 1
