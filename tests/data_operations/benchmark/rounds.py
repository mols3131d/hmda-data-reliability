"""Untimed W0 setup and teardown for workloads starting from loaded Bronze."""

from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from shutil import rmtree
from tempfile import TemporaryDirectory, mkdtemp
from typing import Protocol

from pytest_benchmark.fixture import BenchmarkFixture

from hmda_reliability.data_operations import DataOperationRequest, RawLoadResult
from hmda_reliability.hmda_data import PartitionContentIdentity
from tests.data_operations.benchmark.workload import (
    PreparedWorkload,
    duckdb_runtime_settings,
    run_raw_load,
    verify_loaded_bronze,
)

_OBSERVED_AT = datetime(2026, 1, 1, tzinfo=UTC)
WARMUP_ROUNDS = 1
MEASURED_ROUNDS = 5


class _Pedantic(Protocol):
    def __call__(
        self,
        target: Callable[[], None],
        *,
        setup: Callable[[], None],
        teardown: Callable[[], None],
        rounds: int,
        warmup_rounds: int,
    ) -> None: ...


def run_rounds(
    benchmark: BenchmarkFixture,
    target: Callable[[], None],
    *,
    setup: Callable[[], None],
    teardown: Callable[[], None],
) -> None:
    measure: _Pedantic = benchmark.pedantic
    measure(
        target,
        setup=setup,
        teardown=teardown,
        rounds=MEASURED_ROUNDS,
        warmup_rounds=WARMUP_ROUNDS,
    )
    if benchmark.disabled:
        # pytest-benchmark omits teardown in disabled mode.
        teardown()


def record_workload(
    benchmark: BenchmarkFixture, workload: PreparedWorkload, scenario: str
) -> None:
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
            **duckdb_runtime_settings(),
        }
    )


def benchmark_loaded_bronze[Result](
    benchmark: BenchmarkFixture,
    workload: PreparedWorkload,
    tmp_path: Path,
    *,
    scenario: str,
    run: Callable[[DataOperationRequest], Result],
    verify: Callable[[DataOperationRequest, Result], None],
    dbt_project_dir: Path = Path("dbt"),
) -> None:
    record_workload(benchmark, workload, scenario)

    with TemporaryDirectory(dir=tmp_path) as scratch:
        request: DataOperationRequest
        initial_identity: PartitionContentIdentity
        load_result: RawLoadResult
        result: Result

        def setup() -> None:
            nonlocal request, initial_identity, load_result
            round_dir = Path(mkdtemp(dir=scratch))
            request = DataOperationRequest(
                database_path=round_dir / "bronze.duckdb",
                source_root=workload.source_root,
                source_year=workload.spec.source_year,
                observed_at=_OBSERVED_AT,
                dbt_project_dir=dbt_project_dir,
                dbt_profiles_dir=dbt_project_dir,
                dbt_manifest_path=round_dir / "current" / "manifest.json",
                dbt_run_results_path=round_dir / "current" / "run_results.json",
                dbt_run_target_path=round_dir / "dbt-runs",
            )
            load_result = run_raw_load(request)
            initial_identity = verify_loaded_bronze(
                request, load_result, workload.expected
            )

        def target() -> None:
            nonlocal result
            result = run(request)

        def teardown() -> None:
            try:
                final_identity = verify_loaded_bronze(
                    request, load_result, workload.expected
                )
                assert final_identity == initial_identity
                verify(request, result)
            finally:
                rmtree(request.database_path.parent)

        run_rounds(benchmark, target, setup=setup, teardown=teardown)


def benchmark_rejection[Error: Exception](
    benchmark: BenchmarkFixture,
    tmp_path: Path,
    error_type: type[Error],
    prepare: Callable[[Path], tuple[Callable[[], object], Callable[[Error], None]]],
) -> None:
    """각 라운드의 실제 API 호출부터 예상 예외 포착까지만 측정한다."""
    with TemporaryDirectory(dir=tmp_path) as scratch:
        directory: Path
        run: Callable[[], object]
        verify: Callable[[Error], None]
        failure: Error

        def setup() -> None:
            nonlocal directory, run, verify
            directory = Path(mkdtemp(dir=scratch))
            run, verify = prepare(directory / "bronze.duckdb")

        def target() -> None:
            nonlocal failure
            try:
                run()
            except error_type as exc:
                failure = exc
            else:
                raise AssertionError(f"expected {error_type.__name__}")

        def teardown() -> None:
            nonlocal failure
            try:
                verify(failure)
            finally:
                # 이전 traceback 해제 비용이 다음 라운드의 포착 시간에 섞이지 않게 한다.
                del failure
                rmtree(directory)

        run_rounds(benchmark, target, setup=setup, teardown=teardown)
