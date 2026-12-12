import pytest

from tests.data_operations.benchmark.workload import (
    W0_BENCHMARK_ROWS,
    PreparedWorkload,
    WorkloadSpec,
    build_synthetic_workload,
)


@pytest.fixture(scope="module")
def w0_benchmark_workload(tmp_path_factory: pytest.TempPathFactory) -> PreparedWorkload:
    return build_synthetic_workload(
        WorkloadSpec(row_count=W0_BENCHMARK_ROWS),
        tmp_path_factory.mktemp("w0_source"),
    )
