"""로컬 근거를 먼저 보존하고 선택적 관측의 실패를 조사 결과와 분리한다."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from hmda_reliability.reliability_ai import (
    AgenticReviewInput,
    investigate_incident,
)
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


@pytest.mark.parametrize("failure_point", [None, "start", "update", "end"])
@pytest.mark.integration
def test_observations_surround_real_calls_and_follow_local_raw_retention(
    null_spike_review_material: NullSpikeReviewMaterial,
    tmp_path: Path,
    native_prompt_client: MagicMock,
    failure_point: str | None,
) -> None:
    material = null_spike_review_material
    calls: list[tuple[str, dict[str, object]]] = []

    def start(**kwargs: object) -> MagicMock:
        if failure_point == "start":
            raise RuntimeError("observation unavailable")
        observation = MagicMock()
        observation.trace_id = "a" * 32
        observation.id = "b" * 16
        observation.start_observation.side_effect = start
        calls.append(("start", dict(kwargs)))

        def update(**values: object) -> None:
            if "output" in values:
                assert tuple((tmp_path / "reliability-ai" / "responses").glob("*.txt"))
            if failure_point == "update":
                raise RuntimeError("observation update failed")
            calls.append(("update", dict(values)))

        observation.update.side_effect = update
        if failure_point == "end":
            observation.end.side_effect = RuntimeError("observation end failed")
        return observation

    native_prompt_client.start_observation.side_effect = start
    content = json.dumps({**json.loads(EMPTY_REPORT), "facts": {"delta": 0.9}})
    transport = ScriptedTransport([TransportResponse(content=content)])
    result = investigate_incident(
        AgenticReviewInput(
            incident=material.detection.incident,
            evidence=(material.detection.evidence,),
            draft=material.draft,
            project_revision="observation-regression",
        ),
        settings=investigation_settings(),
        provider=OpenAICompatibleAdapter(investigation_settings(), transport=transport),
        artifact_root=tmp_path,
        observe_io=True,
    )
    assert result.status == "completed"
    assert result.facts["delta"] == pytest.approx(0.2)
    assert len(transport.requests) == 1
    assert result.response_paths[0].read_text(encoding="utf-8") == content
    assert result.manifest_path is not None
    manifest = json.loads(result.manifest_path.read_text(encoding="utf-8"))
    assert (
        manifest["canonical_input"]["deterministic_facts"]["current_null_rate"] == 0.21
    )
    assert manifest["result"]["turns"][0]["attempt_count"] == 1
    if failure_point is None:
        assert [values["as_type"] for event, values in calls if event == "start"] == [
            "agent",
            "generation",
        ]
    else:
        observation_record = json.loads(
            Path(manifest["observation_record_path"]).read_text(encoding="utf-8")
        )
        assert observation_record["errors"]


@pytest.mark.component
def test_native_sdk_records_sibling_generations_and_tool_history(
    null_spike_review_material: NullSpikeReviewMaterial,
    tmp_path: Path,
    native_prompt_client: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from langfuse import Langfuse
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
        InMemorySpanExporter,
    )

    from hmda_reliability.reliability_ai.investigation import service

    exporter = InMemorySpanExporter()
    tracer_provider = TracerProvider()
    client = Langfuse(
        public_key="pk-lf-offline-investigation",
        secret_key="offline",
        base_url="http://localhost:1",
        tracer_provider=tracer_provider,
        span_exporter=exporter,
    )
    monkeypatch.setattr(client, "get_prompt", native_prompt_client.get_prompt)
    monkeypatch.setattr(service, "get_client", lambda: client)
    material = null_spike_review_material
    transport = ScriptedTransport(
        [
            TransportResponse(
                content="Inspect /home/private/raw.csv",
                tool_calls=(
                    ToolCall(
                        id="profile",
                        function=ToolCallFunction(
                            name="compare_profiles", arguments="{}"
                        ),
                    ),
                ),
            ),
            TransportResponse(content=EMPTY_REPORT),
        ]
    )
    try:
        result = investigate_incident(
            AgenticReviewInput(
                incident=material.detection.incident,
                evidence=(material.detection.evidence,),
                draft=material.draft,
                project_revision="native-sdk-offline",
            ),
            settings=investigation_settings(),
            artifact_root=tmp_path,
            observe_io=True,
            provider=OpenAICompatibleAdapter(
                investigation_settings(), transport=transport
            ),
        )
        client.flush()
        spans = exporter.get_finished_spans()
        assert result.status == "completed"
        root = next(span for span in spans if span.name == "investigate-incident")
        children = [span for span in spans if span.name != root.name]
        assert sorted(span.name for span in children) == [
            "compare_profiles",
            "investigate-model",
            "investigate-model",
        ]
        assert all(
            span.parent is not None and span.parent.span_id == root.context.span_id
            for span in children
        )
        generations = [span for span in children if span.name == "investigate-model"]
        inputs: list[str] = []
        for span in generations:
            assert span.attributes is not None
            assert span.attributes["langfuse.observation.prompt.version"] == 7
            observed_input = span.attributes["langfuse.observation.input"]
            assert isinstance(observed_input, str)
            inputs.append(observed_input)
        assert any('"role": "tool"' in value for value in inputs)
        assert all("/home/private" not in value for value in inputs)
        assert (
            result.response_paths[0].read_text(encoding="utf-8")
            == "Inspect /home/private/raw.csv"
        )
    finally:
        client.shutdown()
