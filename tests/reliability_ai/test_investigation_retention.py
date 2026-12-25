"""모델 원문과 도구 요청을 로컬에 보존하고 필수 기록 실패 시 실행을 중단한다."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from hmda_reliability.reliability_ai import (
    AgenticReviewInput,
    investigate_incident,
)
from hmda_reliability.reliability_ai.investigation.tools import ToolRegistry
from hmda_reliability.reliability_ai.store import InvocationEvidenceWriteError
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
@pytest.mark.usefixtures("native_prompt_client")
def test_same_clock_investigations_preserve_distinct_responses(
    null_spike_review_material: NullSpikeReviewMaterial, tmp_path: Path
) -> None:
    material = null_spike_review_material
    review_input = AgenticReviewInput(
        incident=material.detection.incident,
        evidence=(material.detection.evidence,),
        draft=material.draft,
        project_revision="persistence-regression",
    )
    results = []
    for number in (1, 2):
        content = json.dumps({**json.loads(EMPTY_REPORT), "facts": {"number": number}})
        result = investigate_incident(
            review_input,
            settings=investigation_settings(),
            provider=OpenAICompatibleAdapter(
                investigation_settings(),
                transport=ScriptedTransport([TransportResponse(content=content)]),
            ),
            artifact_root=tmp_path,
            clock=lambda: 10.0,
        )
        assert result.status == "completed"
        assert result.response_paths[0].read_text(encoding="utf-8") == content
        assert result.manifest_path is not None
        manifest = json.loads(result.manifest_path.read_text(encoding="utf-8"))
        assert manifest["result"]["facts"]["current_null_rate"] == 0.21
        assert manifest["project_revision"] == "persistence-regression"
        results.append(result)
    assert results[0].invocation_id != results[1].invocation_id
    assert results[0].response_paths != results[1].response_paths


@pytest.mark.parametrize("failed_store", ["response", "manifest"])
@pytest.mark.integration
def test_evidence_write_failure_cannot_be_completed(
    null_spike_review_material: NullSpikeReviewMaterial,
    tmp_path: Path,
    native_prompt_client: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
    failed_store: str,
) -> None:
    from hmda_reliability.reliability_ai.investigation import service

    def fail_write(*args: object, **kwargs: object) -> Path:
        raise InvocationEvidenceWriteError("synthetic storage failure")

    if failed_store == "response":
        monkeypatch.setattr(service.InvocationResponseStore, "write", fail_write)
    else:
        monkeypatch.setattr(service, "write_review_json", fail_write)
    material = null_spike_review_material
    content = json.dumps(
        {
            "findings": [
                {
                    "topic": "null_rate_spike",
                    "description": "Income null rate increased.",
                    "evidence_refs": [material.detection.evidence.evidence_id],
                }
            ],
            "hypotheses": [
                {
                    "hypothesis": "Upstream collection introduced missing values.",
                    "status": "uncertain",
                    "rationale": "The profile changed but upstream logs are absent.",
                }
            ],
            "uncertainties": [
                {
                    "topic": "upstream_pipeline",
                    "description": "The upstream cause is not confirmed.",
                    "needed_evidence": "Collection logs.",
                }
            ],
        }
    )
    transport = ScriptedTransport([TransportResponse(content=content)])
    result = investigate_incident(
        AgenticReviewInput(
            incident=material.detection.incident,
            evidence=(material.detection.evidence,),
            draft=material.draft,
            project_revision="persistence-regression",
        ),
        settings=investigation_settings(),
        provider=OpenAICompatibleAdapter(
            investigation_settings(),
            transport=transport,
        ),
        artifact_root=tmp_path,
        observe_io=True,
    )
    assert result.status == "error"
    assert result.failure_code == f"{failed_store}_persistence_failed"
    if failed_store == "response":
        assert result.response_paths == ()
        assert result.manifest_path is not None
    else:
        assert len(result.response_paths) == 1
        assert result.response_paths[0].read_bytes() == content.encode("utf-8")
        assert result.manifest_path is None
    assert len(result.turns) == 1
    assert result.turns[0].role == "assistant"
    assert result.turns[0].content == content
    assert len(transport.requests) == 1
    assert result.facts == {}
    assert result.findings == ()
    assert result.hypotheses == ()
    assert result.uncertainties == ()
    root = native_prompt_client.start_observation.return_value
    root_outputs = [
        call.kwargs["output"]
        for call in root.update.call_args_list
        if "output" in call.kwargs
    ]
    assert len(root_outputs) == 1
    assert root_outputs[0]["status"] == "error"
    assert root_outputs[0]["failure_code"] == f"{failed_store}_persistence_failed"
    assert root_outputs[0]["facts"] == {}
    assert root_outputs[0]["findings"] == []
    assert root_outputs[0]["hypotheses"] == []
    assert root_outputs[0]["uncertainties"] == []
    if failed_store == "response":
        assert root_outputs[0]["turns"] == []


@pytest.mark.parametrize(
    ("content", "malformed_raw"),
    [
        pytest.param("", False, id="tool-only"),
        pytest.param("  Inspect income.\n\n", False, id="content-and-calls"),
        pytest.param("", True, id="malformed-raw"),
    ],
)
@pytest.mark.integration
def test_tool_call_data_precedes_remote_output_and_survives_manifest_failure(
    null_spike_review_material: NullSpikeReviewMaterial,
    tmp_path: Path,
    native_prompt_client: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
    content: str,
    malformed_raw: bool,
) -> None:
    from hmda_reliability.reliability_ai.investigation import service

    response_directory = tmp_path / "reliability-ai" / "responses"
    expected_call = {
        "id": "retained-call",
        "type": "function",
        "function": {
            "name": "compare_profiles",
            "arguments": '{\n  "column": "income"\n}',
        },
    }
    raw_tool_calls = (
        '[\n  {"id":"raw-call","type":"function","function":'
        '{"name":"compare_profiles","arguments":null},"note":"원문"}\n]\n'
        if malformed_raw
        else None
    )
    expected_calls = [] if malformed_raw else [expected_call]
    expected_payload = {
        "tool_calls": expected_calls,
        "raw_tool_calls": raw_tool_calls,
    }
    call_snapshots: list[dict[Path, bytes]] = []
    text_snapshots: list[dict[Path, bytes]] = []
    dispatch_snapshots: list[dict[Path, bytes]] = []

    def update_generation(**values: object) -> None:
        if "output" in values:
            call_snapshots.append(
                {
                    path: path.read_bytes()
                    for path in response_directory.glob("*-tool-calls.json")
                }
            )
            text_snapshots.append(
                {path: path.read_bytes() for path in response_directory.glob("*.txt")}
            )

    def start_child(**values: object) -> MagicMock:
        observation = MagicMock()
        if values.get("as_type") == "generation":
            observation.update.side_effect = update_generation
        return observation

    root = native_prompt_client.start_observation.return_value
    root.start_observation.side_effect = start_child

    def inspect_profiles(arguments: dict[str, object]) -> dict[str, object]:
        dispatch_snapshots.append(
            {
                path: path.read_bytes()
                for path in response_directory.glob("*-tool-calls.json")
            }
        )
        return {"column": arguments["column"], "checked": True}

    write_review_json = service.write_review_json
    manifest_attempts: list[Path] = []

    def fail_manifest(path: Path, payload: dict[str, object], **kwargs: Any) -> Path:
        if "result" in payload:
            manifest_attempts.append(path)
            raise InvocationEvidenceWriteError("synthetic manifest failure")
        return write_review_json(path, payload, **kwargs)

    monkeypatch.setattr(service, "write_review_json", fail_manifest)
    material = null_spike_review_material
    transport = ScriptedTransport(
        [
            TransportResponse(
                content=content,
                tool_calls=(
                    () if malformed_raw else (ToolCall.model_validate(expected_call),)
                ),
                raw_tool_calls=raw_tool_calls,
            ),
            TransportResponse(content=EMPTY_REPORT),
        ]
    )
    result = investigate_incident(
        AgenticReviewInput(
            incident=material.detection.incident,
            evidence=(material.detection.evidence,),
            draft=material.draft,
            project_revision="tool-retention-regression",
        ),
        settings=investigation_settings(),
        provider=OpenAICompatibleAdapter(investigation_settings(), transport=transport),
        tool_registry=ToolRegistry(profile_comparison_handler=inspect_profiles),
        artifact_root=tmp_path,
        observe_io=True,
    )

    expected_path = (
        response_directory
        / f"{result.invocation_id}-{result.turns[0].turn}-tool-calls.json"
    )
    assert call_snapshots
    assert {path: json.loads(raw) for path, raw in call_snapshots[0].items()} == {
        expected_path: expected_payload
    }
    assert expected_path.read_bytes() == call_snapshots[0][expected_path]
    assert all(snapshot == call_snapshots[0] for snapshot in call_snapshots)
    assert result.turns[0].tool_calls_path == expected_path
    assert result.turns[0].content == content
    assert result.turns[0].tool_calls == tuple(expected_calls)
    assert result.turns[0].raw_tool_calls == raw_tool_calls
    assert result.status == "error"
    assert result.failure_code == "manifest_persistence_failed"
    assert result.manifest_path is None
    assert len(manifest_attempts) == 1
    assert result.facts == {}
    assert result.findings == ()
    assert result.hypotheses == ()
    assert result.uncertainties == ()
    assert text_snapshots[0] == {result.response_paths[0]: content.encode("utf-8")}
    expected_texts = [content] if malformed_raw else [content, EMPTY_REPORT]
    assert [path.read_bytes() for path in result.response_paths] == [
        text.encode("utf-8") for text in expected_texts
    ]
    assert set(response_directory.glob("*.txt")) == set(result.response_paths)
    assert all(path.suffix == ".txt" for path in result.response_paths)
    assert expected_path.stat().st_mode & 0o077 == 0
    assert all(path.stat().st_mode & 0o077 == 0 for path in result.response_paths)
    expected_requests = 1 if malformed_raw else 2
    assert len(transport.requests) == expected_requests
    assert len(call_snapshots) == expected_requests
    if malformed_raw:
        assert dispatch_snapshots == []
        assert result.tool_calls == ()
        assert len(result.turns) == 1
        assert result.turns[0].failure_code == "invalid_provider_tool_calls"
    else:
        assert dispatch_snapshots == [call_snapshots[0]]
        assert [turn.role for turn in result.turns] == [
            "assistant",
            "tool",
            "assistant",
        ]
        assert result.turns[-1].content == EMPTY_REPORT
        assert result.turns[-1].tool_calls_path is None
        assert len(result.tool_calls) == 1
        assert result.tool_calls[0].call_id == "retained-call"
        assert result.tool_calls[0].status == "success"
        assert result.tool_calls[0].arguments == {"column": "income"}
        assert result.tool_calls[0].result == {"column": "income", "checked": True}
        assert result.turns[1].tool_call_id == "retained-call"
        assert json.loads(result.turns[1].content) == result.tool_calls[0].result
    root_outputs = [
        call.kwargs["output"]
        for call in root.update.call_args_list
        if "output" in call.kwargs
    ]
    assert len(root_outputs) == 1
    assert root_outputs[0]["status"] == "error"
    assert root_outputs[0]["failure_code"] == "manifest_persistence_failed"
    assert root_outputs[0]["facts"] == {}
    assert root_outputs[0]["findings"] == []
    assert root_outputs[0]["hypotheses"] == []
    assert root_outputs[0]["uncertainties"] == []
    remote_json = json.dumps(root_outputs)
    assert '"tool_calls_path"' not in remote_json
    assert '"raw_tool_calls"' not in remote_json
    observation_path = (
        tmp_path
        / "reliability-ai"
        / "investigations"
        / f"{result.invocation_id}-observations.json"
    )
    assert json.loads(observation_path.read_bytes()) == {
        "invocation_id": result.invocation_id,
        "errors": [],
    }


@pytest.mark.parametrize("failed_file", ["response", "tool_calls"])
@pytest.mark.integration
def test_tool_call_data_write_failure_stops_before_dispatch_and_remote_output(
    failed_file: str,
    null_spike_review_material: NullSpikeReviewMaterial,
    tmp_path: Path,
    native_prompt_client: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from hmda_reliability.reliability_ai.investigation import service

    write_review_json = service.write_review_json
    failed_paths: list[Path] = []

    def fail_call_data(path: Path, payload: dict[str, object], **kwargs: Any) -> Path:
        if path.name.endswith("-tool-calls.json"):
            failed_paths.append(path)
            raise InvocationEvidenceWriteError("synthetic tool call storage failure")
        return write_review_json(path, payload, **kwargs)

    def fail_response(
        store: service.InvocationResponseStore,
        invocation_id: str,
        *args: object,
        **kwargs: object,
    ) -> Path:
        failed_paths.append(store.path_for(invocation_id))
        raise InvocationEvidenceWriteError("synthetic response storage failure")

    if failed_file == "response":
        monkeypatch.setattr(service.InvocationResponseStore, "write", fail_response)
    else:
        monkeypatch.setattr(service, "write_review_json", fail_call_data)
    dispatches: list[dict[str, object]] = []

    def inspect_profiles(arguments: dict[str, object]) -> dict[str, object]:
        dispatches.append(arguments)
        return {"checked": True}

    content = "  Inspect income.\n\n"
    transport = ScriptedTransport(
        [
            TransportResponse(
                content=content,
                tool_calls=(
                    ToolCall(
                        id="unsaved-call",
                        function=ToolCallFunction(
                            name="compare_profiles", arguments='{"column":"income"}'
                        ),
                    ),
                ),
            ),
            TransportResponse(content=EMPTY_REPORT),
        ]
    )
    material = null_spike_review_material
    result = investigate_incident(
        AgenticReviewInput(
            incident=material.detection.incident,
            evidence=(material.detection.evidence,),
            draft=material.draft,
            project_revision="tool-persistence-failure-regression",
        ),
        settings=investigation_settings(),
        provider=OpenAICompatibleAdapter(investigation_settings(), transport=transport),
        tool_registry=ToolRegistry(profile_comparison_handler=inspect_profiles),
        artifact_root=tmp_path,
        observe_io=True,
    )

    assert result.status == "error"
    assert result.failure_code == "response_persistence_failed"
    assert len(failed_paths) == 1
    assert not failed_paths[0].exists()
    if failed_file == "response":
        assert result.response_paths == ()
    else:
        assert len(result.response_paths) == 1
        assert result.response_paths[0].read_bytes() == content.encode("utf-8")
    assert len(result.turns) == 1
    assert result.turns[0].content == content
    assert result.turns[0].tool_calls[0]["id"] == "unsaved-call"
    assert result.turns[0].tool_calls_path is None
    assert result.tool_calls == ()
    assert dispatches == []
    assert len(transport.requests) == 1
    assert result.manifest_path is not None
    manifest = json.loads(result.manifest_path.read_bytes())
    assert manifest["result"]["failure_code"] == "response_persistence_failed"
    assert manifest["result"]["turns"][0]["tool_calls"][0]["id"] == "unsaved-call"
    root = native_prompt_client.start_observation.return_value
    generation_outputs = [
        call.kwargs["output"]
        for call in root.start_observation.return_value.update.call_args_list
        if "output" in call.kwargs
    ]
    assert generation_outputs == []
    root_outputs = [
        call.kwargs["output"]
        for call in root.update.call_args_list
        if "output" in call.kwargs
    ]
    assert len(root_outputs) == 1
    assert root_outputs[0]["status"] == "error"
    assert root_outputs[0]["failure_code"] == "response_persistence_failed"
    assert not root_outputs[0].get("tool_calls")
    assert all(not turn.get("tool_calls") for turn in root_outputs[0].get("turns", []))
    assert "unsaved-call" not in json.dumps(root_outputs)
    assert "compare_profiles" not in json.dumps(root_outputs)
    assert '"raw_tool_calls"' not in json.dumps(root_outputs)
    assert '"tool_calls_path"' not in json.dumps(root_outputs)


@pytest.mark.integration
@pytest.mark.parametrize("failed_file", ["response", "empty_response", "tool_calls"])
def test_later_write_failure_keeps_only_retained_turns_in_remote_output(
    failed_file: str,
    null_spike_review_material: NullSpikeReviewMaterial,
    tmp_path: Path,
    native_prompt_client: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from hmda_reliability.reliability_ai import store

    sync = store._fsync_directory
    suffix = "-1.txt" if failed_file != "tool_calls" else "-1-tool-calls.json"

    def fail_second_write(directory: Path) -> None:
        if list(directory.glob(f"*{suffix}")):
            raise OSError("injected write failure")
        sync(directory)

    monkeypatch.setattr(store, "_fsync_directory", fail_second_write)
    material = null_spike_review_material
    first = ToolCall(
        id="retained-id",
        function=ToolCallFunction(
            name="compare_profiles", arguments='{"column":"income"}'
        ),
    )
    second = ToolCall(
        id="not-retained-id",
        function=ToolCallFunction(
            name="get_incident_evidence", arguments='{"evidence_id":"unwritten"}'
        ),
    )
    content = "" if failed_file == "empty_response" else "second response"
    transport = ScriptedTransport(
        [
            TransportResponse(content="first response", tool_calls=(first,)),
            TransportResponse(
                content=content,
                tool_calls=(second,) if failed_file == "tool_calls" else (),
            ),
        ]
    )
    result = investigate_incident(
        AgenticReviewInput(
            incident=material.detection.incident,
            evidence=(material.detection.evidence,),
            draft=material.draft,
            project_revision="second-write-failure",
        ),
        settings=investigation_settings(),
        provider=OpenAICompatibleAdapter(investigation_settings(), transport=transport),
        artifact_root=tmp_path,
        observe_io=True,
    )

    assert result.failure_code == "response_persistence_failed"
    assert len(transport.requests) == 2
    assert [record.call_id for record in result.tool_calls] == [first.id]
    expected = [b"first response"]
    if failed_file == "tool_calls":
        expected.append(b"second response")
        assert result.turns[-1].tool_calls[0]["id"] == second.id
        assert result.turns[-1].tool_calls_path is None
    assert [path.read_bytes() for path in result.response_paths] == expected
    calls = result.turns[0].tool_calls_path
    assert calls is not None
    assert json.loads(calls.read_bytes())["tool_calls"] == [
        first.model_dump(mode="json")
    ]
    assert result.manifest_path is not None
    assert (
        json.loads(result.manifest_path.read_bytes())["result"]["turns"][-1]["content"]
        == content
    )

    root = native_prompt_client.start_observation.return_value
    remote = root.update.call_args.kwargs["output"]
    assert [turn["role"] for turn in remote["turns"]] == ["assistant", "tool"]
    assert remote["turns"][0]["content"] == "first response"
    assert remote["turns"][0]["tool_calls"][0]["id"] == first.id
    child = root.start_observation.return_value
    outputs = [
        call.kwargs["output"]
        for call in child.update.call_args_list
        if "output" in call.kwargs
    ]
    assert outputs[0]["content"] == "first response"
    sent = json.dumps([remote, *outputs])
    assert "second response" not in sent
    assert second.id not in sent
    assert "unwritten" not in sent


@pytest.mark.integration
def test_unavailable_provider_keeps_error_metadata_without_a_response(
    null_spike_review_material: NullSpikeReviewMaterial,
    tmp_path: Path,
    native_prompt_client: MagicMock,
) -> None:
    from hmda_reliability.runtime_ai.provider import ProviderTransportError

    material = null_spike_review_material
    transport = MagicMock()
    transport.create.side_effect = ProviderTransportError(
        failure_code="provider_unavailable", retryable=False
    )
    result = investigate_incident(
        AgenticReviewInput(
            incident=material.detection.incident,
            evidence=(material.detection.evidence,),
            draft=material.draft,
            project_revision="unavailable-provider",
        ),
        settings=investigation_settings(),
        provider=OpenAICompatibleAdapter(
            investigation_settings(), transport=transport, clock=lambda: 0.0
        ),
        artifact_root=tmp_path,
        observe_io=True,
    )
    transport.create.assert_called_once()
    assert result.response_paths == ()
    assert result.failure_code == "provider_unavailable"
    root = native_prompt_client.start_observation.return_value
    (turn,) = root.update.call_args.kwargs["output"]["turns"]
    assert turn["failure_code"] == "provider_unavailable"
    assert turn["attempt_count"] == 1
    assert turn["latency_ms"] == 0.0
    generation = root.start_observation.return_value
    generation.update.assert_called_once_with(
        level="ERROR",
        status_message="provider_unavailable",
        metadata={"attempt_count": 1, "latency_ms": 0.0},
    )
