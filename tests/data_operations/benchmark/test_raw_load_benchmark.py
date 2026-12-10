"""Opt-in uncontended raw-load benchmark using pytest-benchmark pedantic mode.

Contract:
    - Excluded from default pytest and CI via the ``benchmark`` marker.
    - Exercises only the public ``load_raw_data(DataOperationRequest)`` boundary on
      per-round temporary DuckDB files without cross-process contention.
    - Verifies the shared oracle in untimed ``teardown`` for every round and removes
      per-round DB/WAL/lock files (with ``tmp_path`` as fail-path fallback).
"""

from __future__ import annotations

from collections.abc import Callable
from itertools import count
from pathlib import Path
from typing import Protocol, TypeVar, cast

import pytest
from pytest_benchmark.fixture import BenchmarkFixture

from hmda_reliability.data_operations import DataOperationRequest, RawLoadResult
from hmda_reliability.hmda_data import PartitionContentIdentity
from tests.data_operations.benchmark.workload import (
    W0_BENCHMARK_ROWS,
    PreparedWorkload,
    WorkloadSpec,
    build_synthetic_workload,
    cleanup_database_files,
    duckdb_runtime_settings,
    run_raw_load,
    verify_loaded_bronze,
)

pytestmark = [pytest.mark.component, pytest.mark.benchmark]


@pytest.fixture(scope="module")
def w0_benchmark_workload(tmp_path_factory: pytest.TempPathFactory) -> PreparedWorkload:
    """Create the read-only W0 Parquet source once before timing begins."""

    source_root = tmp_path_factory.mktemp("w0_source")
    spec = WorkloadSpec(row_count=W0_BENCHMARK_ROWS)
    return build_synthetic_workload(spec, source_root)


_ResultT = TypeVar("_ResultT")


class _TypedPedantic(Protocol):
    def pedantic(
        self,
        target: Callable[..., _ResultT],
        *,
        setup: Callable[[], tuple[tuple[DataOperationRequest], dict[str, object]]],
        teardown: Callable[[DataOperationRequest], None],
        rounds: int = 1,
        warmup_rounds: int = 0,
    ) -> _ResultT: ...


def _record_extra_info(
    benchmark: BenchmarkFixture,
    workload: PreparedWorkload,
    scenario: str,
) -> None:
    runtime = duckdb_runtime_settings()
    benchmark.extra_info.update(
        {
            "workload_id": workload.spec.workload_id,
            "scenario": scenario,
            "row_count": workload.spec.row_count,
            "seed": workload.spec.seed,
            "source_year": workload.spec.source_year,
            "source_bytes": workload.source_bytes,
            "expected_sum_loan_amount": workload.expected.sum_loan_amount,
            "expected_sum_income": workload.expected.sum_income,
            "cache_condition": "warm_os_page_cache",
            "duckdb_threads": runtime["duckdb_threads"],
            "duckdb_memory_limit": runtime["duckdb_memory_limit"],
        }
    )


def _run_raw_load_benchmark(
    benchmark: BenchmarkFixture,
    workload: PreparedWorkload,
    tmp_path: Path,
    *,
    replace: bool,
) -> None:
    scenario = "replace" if replace else "cold-db"
    _record_extra_info(benchmark, workload, scenario)
    round_seq = count(1)
    pre_identities: dict[Path, PartitionContentIdentity] = {}
    results_by_db: dict[Path, RawLoadResult] = {}

    def setup() -> tuple[tuple[DataOperationRequest], dict[str, object]]:
        round_dir = tmp_path / f"round_{next(round_seq)}"
        round_dir.mkdir(parents=True, exist_ok=True)
        request = DataOperationRequest(
            database_path=round_dir / f"{scenario}.duckdb",
            source_root=workload.source_root,
            source_year=workload.spec.source_year,
        )
        if replace:
            initial_result = run_raw_load(request)
            pre_identities[request.database_path] = verify_loaded_bronze(
                request, initial_result, workload.expected
            )
        return (request,), {}

    def target(request: DataOperationRequest) -> RawLoadResult:
        result = run_raw_load(request)
        results_by_db[request.database_path] = result
        return result

    def verify_and_cleanup(
        request: DataOperationRequest, result: RawLoadResult
    ) -> None:
        try:
            post_identity = verify_loaded_bronze(request, result, workload.expected)
            if replace:
                pre_identity = pre_identities.pop(request.database_path)
                assert post_identity == pre_identity
        finally:
            cleanup_database_files(request.database_path)

    def teardown(request: DataOperationRequest) -> None:
        result = results_by_db.pop(request.database_path)
        verify_and_cleanup(request, result)

    typed_benchmark = cast(_TypedPedantic, benchmark)
    result = typed_benchmark.pedantic(
        target,
        setup=setup,
        teardown=teardown,
        rounds=5,
        warmup_rounds=1,
    )
    if benchmark.disabled:
        # When disabled (e.g. --benchmark-disable), pedantic skips teardown.
        request = DataOperationRequest(
            database_path=result.database_path,
            source_root=workload.source_root,
            source_year=workload.spec.source_year,
        )
        results_by_db.pop(request.database_path, None)
        verify_and_cleanup(request, result)


def test_benchmark_raw_load_w0_cold_db(
    benchmark: BenchmarkFixture,
    w0_benchmark_workload: PreparedWorkload,
    tmp_path: Path,
) -> None:
    """Measure uncontended cold-DB raw load with per-round setup/teardown."""

    _run_raw_load_benchmark(benchmark, w0_benchmark_workload, tmp_path, replace=False)


def test_benchmark_raw_load_w0_replace(
    benchmark: BenchmarkFixture,
    w0_benchmark_workload: PreparedWorkload,
    tmp_path: Path,
) -> None:
    """Measure uncontended same-partition replacement on pre-populated temp DB."""

    _run_raw_load_benchmark(benchmark, w0_benchmark_workload, tmp_path, replace=True)
