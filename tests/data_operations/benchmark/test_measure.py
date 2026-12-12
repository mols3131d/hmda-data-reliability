"""분리 실행 보고서의 집계와 실패 처리 검증."""

import json
import subprocess
from pathlib import Path

import pytest

from tests.data_operations.benchmark.measure import _measure, _summary


@pytest.mark.unit
def test_summary_uses_process_samples_and_sample_deviation() -> None:
    samples = [{"median_seconds": value} for value in (1.0, 2.0, 6.0)]
    assert _summary(samples)["median_seconds"] == {
        "median": 2.0,
        "min": 1.0,
        "max": 6.0,
        "stdev": pytest.approx(7**0.5),
    }
    assert _summary(samples[:1])["median_seconds"]["stdev"] is None


@pytest.mark.component
def test_incomplete_worker_report_is_not_published(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def partial_report(command: list[str], *, check: bool) -> None:
        report = Path(command[-1].removeprefix("--benchmark-json="))
        sample = {"extra_info": {"scenario": "profile"}, "stats": {"data": [1.0]}}
        report.write_text(json.dumps({"benchmarks": [sample]}))

    monkeypatch.setattr(subprocess, "run", partial_report)
    output = tmp_path / "profile-1.json"
    with pytest.raises(ValueError, match="unexpected W0 sample"):
        _measure("profile", output)
    assert not output.exists()
