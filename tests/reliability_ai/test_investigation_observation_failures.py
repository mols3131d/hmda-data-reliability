"""같은 조사에서 선택적 관측만 실패시켜 필수 기록과 호출 횟수를 대조한다."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from hmda_reliability.reliability_ai import AgenticReviewInput, investigate_incident
from hmda_reliability.reliability_ai.investigation import tools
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
@pytest.mark.parametrize("stage", ["start", "update", "end"])
def test_observation_failure_preserves_investigation(
    stage: str,
    native_prompt_client: MagicMock,
    null_spike_review_material: NullSpikeReviewMaterial,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fixed_clock() -> float:
        return 10.0

    monkeypatch.setattr(tools, "time", SimpleNamespace(monotonic=fixed_clock))
    material = null_spike_review_material
    review = AgenticReviewInput(
        incident=material.detection.incident,
        evidence=(material.detection.evidence,),
        draft=material.draft,
        project_revision="observation-failure",
    )
    settings = investigation_settings()
    call = ToolCall(
        id="profile",
        function=ToolCallFunction(
            name="compare_profiles", arguments='{"column":"income"}'
        ),
    )

    def run(*, fail: bool) -> dict[str, object]:
        if fail:
            root = native_prompt_client.start_observation.return_value
            if stage == "start":
                native_prompt_client.start_observation.side_effect = RuntimeError
            else:
                for observation in (root, root.start_observation.return_value):
                    getattr(observation, stage).side_effect = RuntimeError
        transport = ScriptedTransport(
            [
                TransportResponse(content="  비교\n", tool_calls=(call,)),
                TransportResponse(content=EMPTY_REPORT),
            ]
        )
        result = investigate_incident(
            review,
            settings=settings,
            observe_io=True,
            clock=fixed_clock,
            provider=OpenAICompatibleAdapter(
                settings, transport=transport, clock=fixed_clock
            ),
            artifact_root=tmp_path,
        )

        assert len(transport.requests) == 2
        assert result.status == "completed"
        assert [record.status for record in result.tool_calls] == ["success"]
        assert [path.read_bytes() for path in result.response_paths] == [
            "  비교\n".encode(),
            EMPTY_REPORT.encode(),
        ]
        calls = result.turns[0].tool_calls_path
        assert calls is not None
        assert json.loads(calls.read_bytes()) == {
            "tool_calls": [call.model_dump(mode="json")],
            "raw_tool_calls": None,
        }
        assert result.manifest_path is not None
        assert result.invocation_id is not None
        manifest = json.loads(result.manifest_path.read_bytes())
        assert manifest["result"] == result.model_dump(mode="json")
        errors = json.loads(Path(manifest.pop("observation_record_path")).read_bytes())[
            "errors"
        ]
        expected = [f"observation_{stage}_failed"] * (1 if stage == "start" else 4)
        assert errors == (expected if fail else [])
        # 실행마다 바뀌는 경로와 관측 메타데이터만 제외한다.
        manifest.pop("trace_id")
        manifest.pop("observation_errors")
        return json.loads(json.dumps(manifest).replace(result.invocation_id, "<id>"))

    baseline = run(fail=False)
    assert run(fail=True) == baseline
