"""Opt-in real dbt build on a fresh, isolated W0 Bronze database."""

import json
from collections import defaultdict
from collections.abc import Iterator
from pathlib import Path
from shutil import copy2, copytree
from tempfile import TemporaryDirectory

import pytest
from pyarrow.parquet import ParquetFile
from pytest_benchmark.fixture import BenchmarkFixture

from hmda_reliability.data_operations import (
    DataOperationRequest,
    DbtBuildResult,
    run_dbt_build,
)
from hmda_reliability.data_platform.duckdb import DuckDBConnectionManager
from tests.data_operations.benchmark.rounds import benchmark_loaded_bronze
from tests.data_operations.benchmark.workload import PreparedWorkload

pytestmark = [pytest.mark.component, pytest.mark.benchmark]

_DBT_SOURCE = Path(__file__).resolve().parents[3] / "dbt"


def _verify_candidate(request: DataOperationRequest, result: DbtBuildResult) -> None:
    assert result.succeeded
    assert result.return_code == 0
    assert result.projection_id
    run_dir = result.manifest_path.parent
    assert run_dir.parent == request.dbt_run_target_path
    assert result.manifest_path == run_dir / "manifest.json"
    assert result.run_results_path == run_dir / "run_results.json"
    assert not request.dbt_manifest_path.exists()
    assert not request.dbt_run_results_path.exists()

    manifest = json.loads(result.manifest_path.read_text(encoding="utf-8"))
    run_results = json.loads(result.run_results_path.read_text(encoding="utf-8"))
    assert (
        manifest["metadata"]["invocation_id"]
        == run_results["metadata"]["invocation_id"]
    )
    tests = {
        unique_id
        for unique_id, node in manifest["nodes"].items()
        if node["resource_type"] == "test"
    }
    assert tests
    assert len({entry["unique_id"] for entry in run_results["results"]}) == len(
        run_results["results"]
    )
    assert {
        entry["unique_id"]: entry["status"] for entry in run_results["results"]
    } == {
        "model.hmda_reliability.stg_hmda_loans": "success",
        "model.hmda_reliability.mart_hmda_loan_outcomes": "success",
        **dict.fromkeys(tests, "pass"),
    }


@pytest.fixture
def isolated_dbt_project(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Path]:
    with TemporaryDirectory(dir=tmp_path) as scratch, monkeypatch.context() as env:
        runtime_dir = Path(scratch)
        project_dir = runtime_dir / "dbt"
        project_dir.mkdir()
        for name in ("dbt_project.yml", "profiles.yml"):
            copy2(_DBT_SOURCE / name, project_dir / name)
        for name in ("models", "macros"):
            copytree(_DBT_SOURCE / name, project_dir / name)
        env.chdir(runtime_dir)
        env.setenv("DBT_LOG_PATH", str(runtime_dir / "dbt-logs"))
        env.setenv("DBT_PARTIAL_PARSE", "false")
        yield project_dir


def test_benchmark_dbt_build_w0(
    benchmark: BenchmarkFixture,
    w0_benchmark_workload: PreparedWorkload,
    tmp_path: Path,
    isolated_dbt_project: Path,
) -> None:
    # Derive expected mart metrics from Parquet, outside DuckDB and dbt.
    groups: dict[tuple[int, str, int], list[tuple[int, int, int]]] = defaultdict(list)
    with ParquetFile(w0_benchmark_workload.source_path) as source:
        for row in source.read().to_pylist():
            key = (row["activity_year"], row["state_code"], row["loan_purpose"])
            groups[key].append((row["action_taken"], row["loan_amount"], row["income"]))

    expected = {
        key: (
            len(rows),
            sum(action in (1, 2) for action, _, _ in rows),
            sum(action in (3, 7) for action, _, _ in rows),
            sum(loan for _, loan, _ in rows) / len(rows),
            sum(income for _, _, income in rows) / len(rows),
        )
        for key, rows in groups.items()
    }
    bronze = w0_benchmark_workload.expected

    def verify(request: DataOperationRequest, result: DbtBuildResult) -> None:
        _verify_candidate(request, result)
        with DuckDBConnectionManager(
            request.database_path, read_only=True
        ) as connection:
            staging = connection.execute(
                """
                SELECT activity_year, source_year, source_file,
                       count(*), sum(loan_amount), sum(income)
                FROM staging.stg_hmda_loans
                GROUP BY activity_year, source_year, source_file
                """
            ).fetchall()
            mart = connection.execute(
                """
                SELECT mart_grain_key, activity_year, state_code, loan_purpose,
                       application_count, approval_count, denial_count, approval_rate,
                       average_loan_amount, average_income
                FROM marts.mart_hmda_loan_outcomes
                """
            ).fetchall()

        assert staging == [
            (
                bronze.source_year,
                bronze.source_year,
                str(w0_benchmark_workload.source_path),
                bronze.row_count,
                bronze.sum_loan_amount,
                bronze.sum_income,
            ),
        ]
        assert len(mart) == len(expected)
        assert {
            (year, state, purpose) for _, year, state, purpose, *_ in mart
        } == expected.keys()
        for (
            grain_key,
            year,
            state,
            purpose,
            applications,
            approvals,
            denials,
            rate,
            loan,
            income,
        ) in mart:
            (
                expected_count,
                expected_approvals,
                expected_denials,
                expected_loan,
                expected_income,
            ) = expected[year, state, purpose]
            assert grain_key == f"{year}:{state}:{purpose}"
            assert (applications, approvals, denials) == (
                expected_count,
                expected_approvals,
                expected_denials,
            )
            assert rate == pytest.approx(
                round(expected_approvals / expected_count, 6), abs=1e-12
            )
            assert loan == pytest.approx(expected_loan)
            assert income == pytest.approx(expected_income)

    benchmark_loaded_bronze(
        benchmark,
        w0_benchmark_workload,
        tmp_path,
        scenario="dbt-build",
        run=run_dbt_build,
        verify=verify,
        dbt_project_dir=isolated_dbt_project,
    )
