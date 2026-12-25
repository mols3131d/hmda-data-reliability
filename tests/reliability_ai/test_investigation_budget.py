"""조사 기한과 도구 한도를 지키고 만료된 결과의 완료 처리를 막는다."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from hmda_reliability.reliability_ai import (
    AgenticReviewInput,
    ReliabilityAISettings,
    investigate_incident,
)
from hmda_reliability.reliability_ai.investigation.tools import ToolRegistry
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
def test_investigate_incident_handles_budget_exhaustion(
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

    transport = ScriptedTransport([])
    adapter = OpenAICompatibleAdapter(investigation_settings(), transport=transport)

    ai_settings = ReliabilityAISettings(workflow_budget_seconds=10.0)

    clock_time = 0.0

    def fake_clock() -> float:
        nonlocal clock_time
        current = clock_time
        clock_time += 100.0  # 다음 호출 시 예산 초과
        return current

    result = investigate_incident(
        review_input,
        settings=investigation_settings(),
        ai_settings=ai_settings,
        provider=adapter,
        artifact_root=tmp_path,
        clock=fake_clock,
    )

    assert result.status == "budget_exhausted"
    assert result.failure_code == "workflow_budget_exhausted"


@pytest.mark.integration
@pytest.mark.usefixtures("native_prompt_client")
def test_budget_expiring_during_preflight_never_starts_provider(
    null_spike_review_material: NullSpikeReviewMaterial, tmp_path: Path
) -> None:
    material = null_spike_review_material
    transport = ScriptedTransport([])
    clock_values = iter((0.0, 0.0, 2.0))

    result = investigate_incident(
        AgenticReviewInput(
            incident=material.detection.incident,
            evidence=(material.detection.evidence,),
            draft=material.draft,
            project_revision="preflight-budget-regression",
        ),
        settings=investigation_settings(),
        ai_settings=ReliabilityAISettings(workflow_budget_seconds=1.0),
        provider=OpenAICompatibleAdapter(investigation_settings(), transport=transport),
        artifact_root=tmp_path,
        clock=lambda: next(clock_values),
    )

    assert result.status == "budget_exhausted"
    assert result.failure_code == "workflow_budget_exhausted"
    assert transport.requests == []


@pytest.mark.integration
@pytest.mark.usefixtures("native_prompt_client")
def test_budget_expiring_during_argument_preflight_never_starts_tool(
    null_spike_review_material: NullSpikeReviewMaterial, tmp_path: Path
) -> None:
    material = null_spike_review_material
    called: list[dict[str, object]] = []
    registry = ToolRegistry(
        profile_comparison_handler=lambda arguments: (
            called.append(arguments) or {"comparison": "observed"}
        )
    )
    call = ToolCall(
        id="expired-dispatch",
        function=ToolCallFunction(
            name="compare_profiles", arguments='{"column":"income"}'
        ),
    )
    transport = ScriptedTransport([TransportResponse(content="", tool_calls=(call,))])
    clock_values = iter((0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 2.0))

    result = investigate_incident(
        AgenticReviewInput(
            incident=material.detection.incident,
            evidence=(material.detection.evidence,),
            draft=material.draft,
            project_revision="dispatch-budget-regression",
        ),
        settings=investigation_settings(),
        ai_settings=ReliabilityAISettings(workflow_budget_seconds=1.0),
        provider=OpenAICompatibleAdapter(investigation_settings(), transport=transport),
        tool_registry=registry,
        artifact_root=tmp_path,
        clock=lambda: next(clock_values),
    )

    assert result.status == "budget_exhausted"
    assert result.failure_code == "workflow_budget_exhausted"
    assert result.tool_calls == ()
    assert called == []


@pytest.mark.parametrize("failure_point", ["parse", "serialization", "manifest"])
@pytest.mark.integration
@pytest.mark.usefixtures("native_prompt_client")
def test_finalization_expiry_preserves_budget_failure_not_completion(
    null_spike_review_material: NullSpikeReviewMaterial,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    failure_point: str,
) -> None:
    from hmda_reliability.reliability_ai import store as store_module
    from hmda_reliability.reliability_ai.investigation import service

    clock_time = 0.0
    parse = service._parse_investigation_payload
    dump = service.InvestigationResult.model_dump
    fsync = store_module._fsync_directory

    def expire_after_parse(content: str) -> dict[str, object]:
        nonlocal clock_time
        parsed = parse(content)
        clock_time = 2.0
        return parsed

    def expire_after_dump(
        result: service.InvestigationResult, *, mode: str = "python"
    ) -> dict[str, object]:
        nonlocal clock_time
        payload = dump(result, mode=mode)
        if result.status == "completed":
            clock_time = 2.0
        return payload

    def expire_during_manifest(directory: Path) -> None:
        nonlocal clock_time
        fsync(directory)
        if directory.name == "investigations":
            clock_time = 2.0

    if failure_point == "parse":
        monkeypatch.setattr(service, "_parse_investigation_payload", expire_after_parse)
    elif failure_point == "serialization":
        monkeypatch.setattr(
            service.InvestigationResult, "model_dump", expire_after_dump
        )
    else:
        monkeypatch.setattr(store_module, "_fsync_directory", expire_during_manifest)
    material = null_spike_review_material
    result = investigate_incident(
        AgenticReviewInput(
            incident=material.detection.incident,
            evidence=(material.detection.evidence,),
            draft=material.draft,
            project_revision="finalization-budget-regression",
        ),
        settings=investigation_settings(),
        ai_settings=ReliabilityAISettings(workflow_budget_seconds=1.0),
        provider=OpenAICompatibleAdapter(
            investigation_settings(),
            transport=ScriptedTransport([TransportResponse(content=EMPTY_REPORT)]),
        ),
        artifact_root=tmp_path,
        clock=lambda: clock_time,
    )
    assert result.status == "budget_exhausted"
    assert result.failure_code == "workflow_budget_exhausted"
    assert result.manifest_path is not None
    assert (
        json.loads(result.manifest_path.read_text())["result"]["status"]
        == "budget_exhausted"
    )
    assert result.response_paths[0].read_text() == EMPTY_REPORT


@pytest.mark.integration
@pytest.mark.usefixtures("native_prompt_client")
def test_batched_tool_calls_cannot_exceed_limit(
    null_spike_review_material: NullSpikeReviewMaterial, tmp_path: Path
) -> None:
    material = null_spike_review_material
    review_input = AgenticReviewInput(
        incident=material.detection.incident,
        evidence=(material.detection.evidence,),
        draft=material.draft,
        project_revision="limit-regression",
    )
    calls = tuple(
        ToolCall(
            id=f"call-{index}",
            function=ToolCallFunction(
                name="get_incident_evidence",
                arguments=json.dumps({"evidence_id": evidence_id}),
            ),
        )
        for index, evidence_id in enumerate(
            [material.detection.evidence.evidence_id, "missing"]
        )
    )
    transport = ScriptedTransport([TransportResponse(content="", tool_calls=calls)])
    result = investigate_incident(
        review_input,
        settings=investigation_settings(),
        ai_settings=ReliabilityAISettings(max_tool_calls=1),
        provider=OpenAICompatibleAdapter(investigation_settings(), transport=transport),
        artifact_root=tmp_path,
    )
    assert result.status == "budget_exhausted"
    assert result.failure_code == "tool_call_budget_exhausted"
    assert len(result.tool_calls) == 1
    assert len(transport.requests) == 1


@pytest.mark.integration
@pytest.mark.usefixtures("native_prompt_client")
def test_final_synthesis_has_no_tools_after_limit(
    null_spike_review_material: NullSpikeReviewMaterial, tmp_path: Path
) -> None:
    material = null_spike_review_material
    call = ToolCall(
        id="only-call",
        function=ToolCallFunction(
            name="get_incident_evidence",
            arguments=json.dumps(
                {"evidence_id": material.detection.evidence.evidence_id}
            ),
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
            project_revision="limit-regression",
        ),
        settings=investigation_settings(),
        ai_settings=ReliabilityAISettings(max_tool_calls=1),
        provider=OpenAICompatibleAdapter(investigation_settings(), transport=transport),
        artifact_root=tmp_path,
    )
    assert result.status == "completed"
    assert transport.requests[1].tools is None
    assert transport.requests[1].tool_choice == "none"


@pytest.mark.integration
@pytest.mark.usefixtures("native_prompt_client")
@pytest.mark.parametrize("after_write", [9.0, 10.0, 11.0])
def test_deadline_after_tool_call_retention_controls_dispatch(
    null_spike_review_material: NullSpikeReviewMaterial,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    after_write: float,
) -> None:
    from hmda_reliability.reliability_ai import store

    now = 0.0
    sync = store._fsync_directory

    def advance_on_write(path: Path) -> None:
        nonlocal now
        sync(path)
        if path.name == "responses" and list(path.glob("*-tool-calls.json")):
            now = after_write

    monkeypatch.setattr(store, "_fsync_directory", advance_on_write)
    material = null_spike_review_material
    call = ToolCall(
        id="budget",
        function=ToolCallFunction(
            name="compare_profiles", arguments='{"column":"income"}'
        ),
    )
    transport = ScriptedTransport(
        [
            TransportResponse(content=" 비교\n", tool_calls=(call,)),
            TransportResponse(content=EMPTY_REPORT),
        ]
    )
    dispatches: list[float] = []
    registry = ToolRegistry(
        profile_comparison_handler=lambda _: dispatches.append(now) or {"ok": True}
    )
    result = investigate_incident(
        AgenticReviewInput(
            incident=material.detection.incident,
            evidence=(material.detection.evidence,),
            draft=material.draft,
            project_revision="retention-budget",
        ),
        settings=investigation_settings(),
        ai_settings=ReliabilityAISettings(workflow_budget_seconds=10),
        provider=OpenAICompatibleAdapter(
            investigation_settings(), transport=transport, clock=lambda: now
        ),
        tool_registry=registry,
        artifact_root=tmp_path,
        clock=lambda: now,
    )
    assert result.response_paths[0].read_bytes() == " 비교\n".encode()
    calls = result.turns[0].tool_calls_path
    assert calls is not None
    assert json.loads(calls.read_bytes())["tool_calls"] == [
        call.model_dump(mode="json")
    ]
    assert result.manifest_path is not None
    assert json.loads(result.manifest_path.read_bytes())["result"] == result.model_dump(
        mode="json"
    )
    if after_write < 10:
        assert result.status == "completed"
        assert dispatches == [9.0]
        assert len(transport.requests) == 2
    else:
        assert result.status == "budget_exhausted"
        assert result.failure_code == "workflow_budget_exhausted"
        assert dispatches == []
        assert len(transport.requests) == 1


@pytest.mark.integration
@pytest.mark.parametrize("stage", ["generation", "tool"])
def test_observation_start_consuming_remaining_budget_prevents_call(
    stage: str,
    native_prompt_client: MagicMock,
    null_spike_review_material: NullSpikeReviewMaterial,
    tmp_path: Path,
) -> None:
    now = 0.0
    expired = MagicMock()

    def start(*, as_type: str, **kwargs: object) -> MagicMock:
        nonlocal now
        if as_type == stage:
            now = 1.0
            return expired
        return MagicMock()

    root = native_prompt_client.start_observation.return_value
    root.start_observation.side_effect = start
    material = null_spike_review_material
    call = ToolCall(
        id="deadline",
        function=ToolCallFunction(
            name="compare_profiles",
            arguments='{"column":"income"}',
        ),
    )
    transport = ScriptedTransport([TransportResponse(content="", tool_calls=(call,))])
    handler = MagicMock(return_value={"ok": True})
    result = investigate_incident(
        AgenticReviewInput(
            incident=material.detection.incident,
            evidence=(material.detection.evidence,),
            draft=material.draft,
            project_revision="observation-deadline",
        ),
        settings=investigation_settings(),
        ai_settings=ReliabilityAISettings(workflow_budget_seconds=1),
        provider=OpenAICompatibleAdapter(investigation_settings(), transport=transport),
        artifact_root=tmp_path,
        tool_registry=ToolRegistry(profile_comparison_handler=handler),
        clock=lambda: now,
    )
    assert result.status == "budget_exhausted"
    assert result.failure_code == "workflow_budget_exhausted"
    assert (
        len(transport.requests)
        == len(result.response_paths)
        == (1 if stage == "tool" else 0)
    )
    handler.assert_not_called()
    expired.end.assert_called_once_with()
