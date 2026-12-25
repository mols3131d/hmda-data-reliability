"""모델이 요청한 도구의 유효성과 중복을 판정하고 실행 결과를 다음 턴에 전달한다."""

from __future__ import annotations

import json
from functools import partial
from pathlib import Path
from unittest.mock import MagicMock

import httpx
import pytest
from openai import OpenAI

from hmda_reliability.reliability_ai import (
    AgenticReviewInput,
    investigate_incident,
)
from hmda_reliability.reliability_ai.context import project_remote_output
from hmda_reliability.reliability_ai.investigation.tools import ToolRegistry
from hmda_reliability.runtime_ai import provider as provider_module
from hmda_reliability.runtime_ai.contracts import (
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


@pytest.mark.integration
def test_investigate_incident_dynamic_tool_calling_loop(
    null_spike_review_material: NullSpikeReviewMaterial,
    tmp_path: Path,
    native_prompt_client: MagicMock,
) -> None:
    material = null_spike_review_material
    evidence = material.detection.evidence.model_copy(
        update={
            "payload": {
                **material.detection.evidence.payload,
                "credentials": "private-evidence-value",
                "local_path": "/home/private/raw.csv",
            }
        }
    )
    review_input = AgenticReviewInput(
        incident=material.detection.incident,
        evidence=(evidence,),
        draft=material.draft,
        project_revision="rev-1",
    )

    ev_id = material.detection.evidence.evidence_id

    # 1차 응답: 도구 호출 요청
    r1 = TransportResponse(
        content="",
        tool_calls=(
            ToolCall(
                id="call_1",
                function=ToolCallFunction(
                    name="get_incident_evidence",
                    arguments=json.dumps({"evidence_id": ev_id}),
                ),
            ),
            ToolCall(
                id="impact-call",
                function=ToolCallFunction(
                    name="inspect_dbt_impact",
                    arguments=json.dumps(
                        {"asset_name": review_input.incident.asset_name}
                    ),
                ),
            ),
        ),
    )
    # 2차 응답: 조사 완료 JSON 보고서
    final_report = {
        "facts": {"column": "income", "delta": 0.2},
        "findings": [
            {
                "topic": "null_rate_spike",
                "description": "income 컬럼의 결측치가 20%p 급증함",
                "evidence_refs": [ev_id],
            }
        ],
        "hypotheses": [
            {
                "hypothesis": "원천 수집 단계 결측치 유입",
                "status": "supported",
                "rationale": "프로파일 증거와 일치",
            }
        ],
        "uncertainties": [
            {
                "topic": "upstream_pipeline",
                "description": "상위 파이프라인 에러 여부 미확인",
                "needed_evidence": "오케스트레이션 로그",
            }
        ],
    }
    r2 = TransportResponse(content=json.dumps(final_report, ensure_ascii=False))

    transport = ScriptedTransport([r1, r2])
    adapter = OpenAICompatibleAdapter(investigation_settings(), transport=transport)
    dbt_manifest = tmp_path / "manifest.json"
    dbt_results = tmp_path / "run_results.json"
    dbt_manifest.write_text(
        json.dumps(
            {
                "sources": {
                    "source.test.hmda_loans": {"name": "hmda_loans", "schema": "raw"}
                },
                "nodes": {
                    "model.test.staging": {
                        "name": "staging",
                        "depends_on": {"nodes": ["source.test.hmda_loans"]},
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    dbt_results.write_text("{}", encoding="utf-8")

    result = investigate_incident(
        review_input,
        settings=investigation_settings(),
        provider=adapter,
        dbt_artifact_paths=(dbt_manifest, dbt_results),
        artifact_root=tmp_path,
    )

    assert result.status == "completed"
    assert len(result.tool_calls) == 2
    assert result.tool_calls[0].tool_name == "get_incident_evidence"
    assert result.tool_calls[0].status == "success"
    assert result.tool_calls[1].tool_name == "inspect_dbt_impact"
    assert result.tool_calls[1].status == "success"
    assert result.tool_calls[1].result["downstream_assets"] == ["staging"]
    assert len(result.findings) == 1
    assert result.findings[0].topic == "null_rate_spike"
    assert len(result.hypotheses) == 1
    assert result.hypotheses[0].status == "supported"
    assert len(result.uncertainties) == 1
    assert result.facts == {
        "target_column": "income",
        **review_input.deterministic_facts.model_dump(mode="json"),
    }
    messages = json.dumps(
        [request.model_dump(mode="json") for request in transport.requests]
    )
    assert "private-evidence-value" not in messages
    assert "/home/private" not in messages
    assert str(tmp_path) not in messages
    initial_input = json.loads(transport.requests[0].messages[1].content)
    assert initial_input["deterministic_facts"]["current_null_rate"] == 0.21
    assert initial_input["evidence"][0]["evidence_id"] == ev_id
    native_prompt_client.get_prompt.assert_called_once()
    assert result.manifest_path is not None
    manifest = json.loads(result.manifest_path.read_text(encoding="utf-8"))
    assert manifest["prompt"]["version"] == 7
    assert manifest["prompt"]["name"] == "hmda-reliability-ai/investigation"
    assert manifest["dbt_artifact_paths"] == [str(dbt_manifest), str(dbt_results)]
    assert len(manifest["compiled_message_digests"]) == 2
    assert transport.requests[1].messages[-1].role == "tool"
    assert json.loads(transport.requests[1].messages[-1].content)[
        "downstream_assets"
    ] == ["staging"]


@pytest.mark.parametrize(
    ("call_id", "tool_name", "arguments", "call_type"),
    [
        ("", "get_incident_evidence", "{}", "function"),
        (" ", "get_incident_evidence", "{}", "function"),
        ("call_1", "", "{}", "function"),
        ("call_1", " ", "{}", "function"),
        ("call_1", "get_incident_evidence", None, "function"),
        ("call_1", "get_incident_evidence", {}, "function"),
        (
            "call_1",
            "get_incident_evidence",
            json.loads("[" * 300 + "0" + "]" * 300),
            "function",
        ),
        ("call_1", "get_incident_evidence", "{}", "unsupported"),
    ],
)
@pytest.mark.parametrize("include_valid_call", [False, True])
@pytest.mark.integration
@pytest.mark.usefixtures("native_prompt_client")
def test_invalid_sdk_tool_calls_fail_without_losing_response(
    call_id: str,
    tool_name: str,
    arguments: object,
    call_type: str,
    include_valid_call: bool,
    null_spike_review_material: NullSpikeReviewMaterial,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    material = null_spike_review_material
    raw_calls = [
        {
            "id": call_id,
            "type": call_type,
            "function": {"name": tool_name, "arguments": arguments},
        }
    ]
    if include_valid_call:
        raw_calls.insert(
            0,
            {
                "id": "valid_call",
                "type": "function",
                "function": {"name": "get_incident_evidence", "arguments": "{}"},
            },
        )
    requests: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            200,
            json={
                "id": "invalid-tool-completion",
                "object": "chat.completion",
                "created": 0,
                "model": "test-model",
                "choices": [
                    {
                        "index": 0,
                        "message": {
                            "role": "assistant",
                            "content": EMPTY_REPORT,
                            "tool_calls": raw_calls,
                        },
                        "finish_reason": "tool_calls",
                    }
                ],
            },
        )

    settings = investigation_settings().model_copy(update={"max_retries": 2})
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        monkeypatch.setattr(
            provider_module, "OpenAI", partial(OpenAI, http_client=client)
        )
        result = investigate_incident(
            AgenticReviewInput(
                incident=material.detection.incident,
                evidence=(material.detection.evidence,),
                draft=material.draft,
                project_revision="invalid-tool-regression",
            ),
            settings=settings,
            artifact_root=tmp_path,
        )

    assert result.status == "error"
    assert result.failure_code == "invalid_provider_tool_calls"
    assert len(requests) == 1
    assert result.tool_calls == ()
    assert result.findings == ()
    assert result.response_paths[0].read_text(encoding="utf-8") == EMPTY_REPORT
    assert result.manifest_path is not None
    manifest = json.loads(result.manifest_path.read_text(encoding="utf-8"))
    turn = manifest["result"]["turns"][0]
    assert json.loads(turn["raw_tool_calls"]) == raw_calls
    assert turn["tool_calls"] == []
    assert turn["failure_code"] == "invalid_provider_tool_calls"
    assert "raw_tool_calls" not in project_remote_output(turn)


@pytest.mark.parametrize("raw_calls", [None, []])
@pytest.mark.integration
@pytest.mark.usefixtures("native_prompt_client")
def test_sdk_tool_completion_requires_calls_before_accepting_report(
    raw_calls: list[object] | None,
    null_spike_review_material: NullSpikeReviewMaterial,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    material = null_spike_review_material

    def respond(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "id": "missing-tool-completion",
                "object": "chat.completion",
                "created": 0,
                "model": "test-model",
                "choices": [
                    {
                        "index": 0,
                        "message": {
                            "role": "assistant",
                            "content": EMPTY_REPORT,
                            "tool_calls": raw_calls,
                        },
                        "finish_reason": "tool_calls",
                    }
                ],
            },
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        monkeypatch.setattr(
            provider_module, "OpenAI", partial(OpenAI, http_client=client)
        )
        result = investigate_incident(
            AgenticReviewInput(
                incident=material.detection.incident,
                evidence=(material.detection.evidence,),
                draft=material.draft,
                project_revision="missing-tool-regression",
            ),
            settings=investigation_settings(),
            artifact_root=tmp_path,
        )

    assert result.status == "error"
    assert result.failure_code == "invalid_provider_tool_calls"
    assert result.tool_calls == ()
    assert result.turns[0].raw_tool_calls is not None
    assert json.loads(result.turns[0].raw_tool_calls) == raw_calls
    assert result.response_paths[0].read_text(encoding="utf-8") == EMPTY_REPORT


@pytest.mark.integration
@pytest.mark.usefixtures("native_prompt_client")
def test_duplicate_sdk_tool_call_ids_fail_before_dispatch(
    null_spike_review_material: NullSpikeReviewMaterial,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    material = null_spike_review_material
    raw_calls = [
        {
            "id": "dup_call",
            "type": "function",
            "function": {
                "name": "compare_profiles",
                "arguments": '{"column":"income"}',
            },
        },
        {
            "id": " dup_call ",
            "type": "function",
            "function": {
                "name": "compare_profiles",
                "arguments": "{}",
            },
        },
    ]
    requests: list[httpx.Request] = []
    spy_calls: list[dict[str, object]] = []

    def spy_handler(arguments: dict[str, object]) -> dict[str, object]:
        spy_calls.append(dict(arguments))
        return {"ok": True}

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            200,
            json={
                "id": "duplicate-id-tool-completion",
                "object": "chat.completion",
                "created": 0,
                "model": "test-model",
                "choices": [
                    {
                        "index": 0,
                        "message": {
                            "role": "assistant",
                            "content": EMPTY_REPORT,
                            "tool_calls": raw_calls,
                        },
                        "finish_reason": "tool_calls",
                    }
                ],
            },
        )

    settings = investigation_settings().model_copy(update={"max_retries": 2})
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        monkeypatch.setattr(
            provider_module, "OpenAI", partial(OpenAI, http_client=client)
        )
        result = investigate_incident(
            AgenticReviewInput(
                incident=material.detection.incident,
                evidence=(material.detection.evidence,),
                draft=material.draft,
                project_revision="duplicate-tool-id-regression",
            ),
            settings=settings,
            tool_registry=ToolRegistry(profile_comparison_handler=spy_handler),
            artifact_root=tmp_path,
        )

    assert result.status == "error"
    assert result.failure_code == "invalid_provider_tool_calls"
    assert len(requests) == 1
    assert spy_calls == []
    assert result.tool_calls == ()
    assert result.response_paths[0].read_text(encoding="utf-8") == EMPTY_REPORT
    assert result.manifest_path is not None
    manifest = json.loads(result.manifest_path.read_text(encoding="utf-8"))
    turn = manifest["result"]["turns"][0]
    assert json.loads(turn["raw_tool_calls"]) == raw_calls
    assert turn["tool_calls"] == []
    assert turn["failure_code"] == "invalid_provider_tool_calls"


@pytest.mark.integration
@pytest.mark.usefixtures("native_prompt_client")
def test_investigate_incident_detects_duplicate_tool_call_cycle(
    null_spike_review_material: NullSpikeReviewMaterial,
    tmp_path: Path,
) -> None:
    material = null_spike_review_material
    review_input = AgenticReviewInput(
        incident=material.detection.incident,
        evidence=(material.detection.evidence,),
        draft=material.draft,
        project_revision="rev-1",
    )

    ev_id = material.detection.evidence.evidence_id
    duplicate_call = ToolCall(
        id="call_dup",
        function=ToolCallFunction(
            name="get_incident_evidence",
            arguments=json.dumps({"evidence_id": ev_id}),
        ),
    )

    # ID나 JSON 공백이 달라도 동일한 도구와 인자는 재실행하지 않는다.
    repeated = ToolCall(
        id="different-id",
        function=ToolCallFunction(
            name="get_incident_evidence",
            arguments=json.dumps({"evidence_id": ev_id}, indent=2),
        ),
    )
    r1 = TransportResponse(content="", tool_calls=(duplicate_call,))
    r2 = TransportResponse(content="", tool_calls=(repeated,))

    transport = ScriptedTransport([r1, r2])
    adapter = OpenAICompatibleAdapter(investigation_settings(), transport=transport)

    result = investigate_incident(
        review_input,
        settings=investigation_settings(),
        provider=adapter,
        artifact_root=tmp_path,
    )

    assert result.status == "tool_cycle_detected"
    assert result.failure_code == "duplicate_tool_call_cycle"
    assert len(transport.requests) == len(result.response_paths) == 2
    assert [record.call_id for record in result.tool_calls] == ["call_dup"]


@pytest.mark.integration
@pytest.mark.usefixtures("native_prompt_client")
def test_malformed_tool_arguments_with_observation_remain_tool_errors(
    null_spike_review_material: NullSpikeReviewMaterial,
    tmp_path: Path,
) -> None:
    material = null_spike_review_material
    transport = ScriptedTransport(
        [
            TransportResponse(
                content="",
                tool_calls=(
                    ToolCall(
                        id="malformed",
                        function=ToolCallFunction(
                            name="compare_profiles", arguments="{broken"
                        ),
                    ),
                ),
            ),
            TransportResponse(content=EMPTY_REPORT),
        ]
    )
    result = investigate_incident(
        AgenticReviewInput(
            incident=material.detection.incident,
            evidence=(material.detection.evidence,),
            draft=material.draft,
            project_revision="malformed-observation-regression",
        ),
        settings=investigation_settings(),
        provider=OpenAICompatibleAdapter(investigation_settings(), transport=transport),
        artifact_root=tmp_path,
        observe_io=True,
    )

    assert result.status == "completed"
    assert result.tool_calls[0].status == "error"
    assert result.tool_calls[0].result == {"error": "invalid_arguments"}
    assert transport.requests[1].messages[-1].tool_call_id == "malformed"
    assert "invalid_arguments" in transport.requests[1].messages[-1].content
