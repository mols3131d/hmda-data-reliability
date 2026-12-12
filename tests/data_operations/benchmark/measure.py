"""명시적으로 선택한 W0 시나리오마다 새 Linux pytest 프로세스를 실행한다."""

import argparse
import json
import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from statistics import median, stdev
from tempfile import TemporaryDirectory

import pytest
from pytest_benchmark.fixture import BenchmarkFixture

_DIRECTORY = Path("tests/data_operations/benchmark")
_BACKFILL = "test_recovery_benchmark.py::test_benchmark_approved_backfill_w0"
_NODES = {
    "cold-db": "test_raw_load_benchmark.py::test_benchmark_raw_load_w0_cold_db",
    "replace": "test_raw_load_benchmark.py::test_benchmark_raw_load_w0_replace",
    "profile": "test_quality_benchmark.py::test_benchmark_profile_w0",
    "quality-gate": "test_quality_benchmark.py::test_benchmark_quality_gate_w0",
    "quality-gate-blocked": (
        "test_quality_benchmark.py::test_benchmark_blocked_quality_gate_w0"
    ),
    "dbt-build": "test_dbt_build_benchmark.py::test_benchmark_dbt_build_w0",
    "approved-backfill": f"{_BACKFILL}[uncontended]",
    "approved-backfill-lock-wait": f"{_BACKFILL}[lock-wait]",
    "rejected-backfill": (
        "test_recovery_benchmark.py::test_benchmark_rejected_backfill_w0"
    ),
}


@pytest.hookimpl(wrapper=True)
def pytest_runtest_call(item: pytest.Function) -> Iterator[None]:
    # 테스트 본문의 마지막 검증까지 포함하고 보고서 생성용 자식은 제외한다.
    import resource

    yield
    benchmark = item.funcargs["benchmark"]
    assert isinstance(benchmark, BenchmarkFixture)
    benchmark.extra_info.update(
        worker_pid=os.getpid(),
        worker_peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        children_peak_rss_kib=resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss,
    )


def _measure(scenario: str, output: Path) -> dict[str, float]:
    with TemporaryDirectory(dir=output.parent) as scratch:
        report = Path(scratch) / "report.json"
        subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                "-q",
                "-n",
                "0",
                "-m",
                "benchmark",
                "-p",
                "tests.data_operations.benchmark.measure",
                str(_DIRECTORY / _NODES[scenario]),
                f"--benchmark-json={report}",
            ],
            check=True,
        )
        (sample,) = json.loads(report.read_text())["benchmarks"]
        info = sample["extra_info"]
        if info["scenario"] != scenario or len(sample["stats"]["data"]) != 5:
            raise ValueError(f"unexpected W0 sample for {scenario}")
        metrics = {
            "median_seconds": sample["stats"]["median"],
            "worker_peak_rss_kib": info["worker_peak_rss_kib"],
            "children_peak_rss_kib": info["children_peak_rss_kib"],
        }
        report.rename(output)
        return metrics


def _summary(samples: list[dict[str, float]]) -> dict[str, dict[str, float | None]]:
    result: dict[str, dict[str, float | None]] = {}
    for metric in samples[0]:
        values = [sample[metric] for sample in samples]
        result[metric] = {
            "median": median(values),
            "min": min(values),
            "max": max(values),
            "stdev": stdev(values) if len(values) > 1 else None,
        }
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="새 결과 디렉터리")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--scenario", choices=_NODES, action="append")
    args = parser.parse_args()
    if sys.platform != "linux" or args.repeat < 1:
        parser.error("Linux에서만 실행할 수 있고 반복 횟수는 양수여야 합니다.")
    args.output.mkdir(parents=True, exist_ok=False)
    summary = {}
    for scenario in dict.fromkeys(args.scenario or _NODES):
        samples = [
            _measure(scenario, args.output / f"{scenario}-{index}.json")
            for index in range(1, args.repeat + 1)
        ]
        summary[scenario] = _summary(samples)
    (args.output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")


if __name__ == "__main__":
    main()
