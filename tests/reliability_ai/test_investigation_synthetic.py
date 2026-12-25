"""합성 조사 입력은 고정된 결측 급증 사례와 dbt 산출물만 허용한다."""

from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

import pytest

from hmda_reliability.reliability_ai.investigation import synthetic, tools
from hmda_reliability.runtime_ai.contracts import (
    ChatCompletionRequest,
    ToolCall,
    ToolCallFunction,
)

pytestmark = pytest.mark.component


def test_zero_baseline_profile_is_pinned() -> None:
    review = synthetic.null_spike("c5cae6bc")

    assert review.project_revision == "c5cae6bc"
    assert review.target_column == "income"
    assert review.deterministic_facts.model_dump() == {
        "baseline_null_rate": 0,
        "current_null_rate": 0.12,
        "delta": 0.12,
        "threshold": 0.05,
    }
    assert review.incident.evidence_refs == ["ev_null_spike_raw_hmda_loans_2025_income"]


@pytest.mark.parametrize("revision", ["f" * 6, "a" * 41, "ABCD123", "/home/private"])
def test_arbitrary_revision_is_not_accepted(revision: str) -> None:
    with pytest.raises(ValueError, match="revision"):
        synthetic.null_spike(revision)


def _pair(directory: Path) -> tuple[Path, Path]:
    manifest, results = directory / "manifest.json", directory / "run_results.json"
    manifest.write_bytes(synthetic.MANIFEST_BYTES)
    results.write_bytes(synthetic.RESULTS_BYTES)
    return manifest, results


def test_synthetic_tool_is_scoped_to_one_projection(tmp_path: Path) -> None:
    review = synthetic.null_spike("c5cae6bc")
    registry = synthetic.synthetic_registry(review, _pair(tmp_path))
    assert [tool.function.name for tool in registry.definitions] == [
        "inspect_dbt_impact"
    ]
    record, _ = registry.execute(_impact_call())
    assert record.result["downstream_assets"] == ["staging"]
    assert record.result["provenance"]["projection_id"] == synthetic.PROJECTION_ID


@pytest.mark.parametrize("index", [0, 1])
def test_non_fixture_dbt_files_are_refused(tmp_path: Path, index: int) -> None:
    pair = _pair(tmp_path)
    pair[index].write_bytes(b'{"credentials":"excluded"}')
    with pytest.raises(ValueError, match="projection"):
        synthetic.synthetic_registry(synthetic.null_spike("c5cae6bc"), pair)


def test_projection_timestamp_is_taken_before_unlock(tmp_path: Path) -> None:
    registry = synthetic.synthetic_registry(
        synthetic.null_spike("c5cae6bc"), _pair(tmp_path)
    )
    observed = datetime(2026, 12, 26, tzinfo=UTC)
    with (
        patch.object(tools, "artifact_projection_lock") as lock,
        patch.object(tools, "datetime") as clock,
    ):
        clock.now.side_effect = lambda tz: (
            observed
            if lock.return_value.__enter__.called
            and not lock.return_value.__exit__.called
            else observed.replace(day=27)
        )
        record, _ = registry.execute(_impact_call())
    assert record.result["provenance"]["observed_at"] == observed.isoformat()


@pytest.mark.parametrize(
    ("scenario", "after_store", "after_publish"),
    [("success", 9.0, 9.0), ("expired", 11.0, 11.0), ("late_publication", 9.0, 11.0)],
)
def test_virtual_deadline_points(
    scenario: str, after_store: float, after_publish: float
) -> None:
    simulation = synthetic.Simulation(synthetic.Scenario(scenario))
    request = ChatCompletionRequest(
        model="test",
        messages=(),
        temperature=0,
        max_tokens=1024,
        response_format=None,
        stream=False,
    )
    response = simulation.create(request)
    assert response.tool_calls[0].function.name == "inspect_dbt_impact"
    assert simulation.now == 8.0
    assert simulation.sample("after_store") == after_store
    assert simulation.sample("publish") == after_store
    assert simulation.sample("publish") == after_publish


def _impact_call() -> ToolCall:
    return ToolCall(
        id="impact",
        function=ToolCallFunction(
            name="inspect_dbt_impact",
            arguments='{"asset_name":"raw.hmda_loans"}',
        ),
    )
