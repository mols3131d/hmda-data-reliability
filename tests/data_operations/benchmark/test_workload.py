"""Correctness verification for synthetic W0 workload builder and shared oracle.

Contract:
    - Synthetic Parquet generation is deterministic and matches the pure-Python
      reference aggregate.
    - Public ``load_raw_data`` cold load and partition replace preserve the shared
      oracle and ``partition_content_identity`` invariants.
    - Corrupted Bronze state is rejected by the oracle.

Scope:
    Default-suite component tests (no ``benchmark`` marker, no timing assertions).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from hmda_reliability.data_operations import DataOperationRequest
from hmda_reliability.data_platform.duckdb import DuckDBConnectionManager
from tests.data_operations.benchmark.workload import (
    W0_CORRECTNESS_ROWS,
    WorkloadSpec,
    build_synthetic_workload,
    read_source_aggregate,
    run_raw_load,
    verify_loaded_bronze,
)

pytestmark = pytest.mark.component


def test_synthetic_w0_source_matches_pure_python_reference(tmp_path: Path) -> None:
    """Generated W0 Parquet must be reproducible and match pure-Python sums."""

    spec = WorkloadSpec(row_count=W0_CORRECTNESS_ROWS)
    first = build_synthetic_workload(spec, tmp_path / "first")
    second = build_synthetic_workload(spec, tmp_path / "second")

    assert first.expected == second.expected
    assert read_source_aggregate(first.source_path, spec.source_year) == first.expected
    assert (
        read_source_aggregate(second.source_path, spec.source_year) == second.expected
    )


def test_w0_cold_db_load_matches_shared_oracle(tmp_path: Path) -> None:
    """Public load_raw_data on a fresh DB must satisfy all shared oracle checks."""

    spec = WorkloadSpec(row_count=W0_CORRECTNESS_ROWS)
    prepared = build_synthetic_workload(spec, tmp_path / "source")
    request = DataOperationRequest(
        database_path=tmp_path / "db" / "cold.duckdb",
        source_root=prepared.source_root,
        source_year=spec.source_year,
    )

    result = run_raw_load(request)
    identity = verify_loaded_bronze(request, result, prepared.expected)

    assert identity.row_count == spec.row_count


def test_w0_replace_is_idempotent_and_detects_single_row_mutation(
    tmp_path: Path,
) -> None:
    """Same-input replace keeps digest; single-row change updates digest and sum."""

    base_spec = WorkloadSpec(row_count=W0_CORRECTNESS_ROWS)
    base_workload = build_synthetic_workload(base_spec, tmp_path / "base_source")
    db_path = tmp_path / "db" / "replace.duckdb"
    base_request = DataOperationRequest(
        database_path=db_path,
        source_root=base_workload.source_root,
        source_year=base_spec.source_year,
    )

    first_identity = verify_loaded_bronze(
        base_request, run_raw_load(base_request), base_workload.expected
    )
    second_identity = verify_loaded_bronze(
        base_request, run_raw_load(base_request), base_workload.expected
    )
    assert second_identity == first_identity

    mutated_spec = WorkloadSpec(row_count=W0_CORRECTNESS_ROWS, mutate_first_row=True)
    mutated_workload = build_synthetic_workload(
        mutated_spec, tmp_path / "mutated_source"
    )
    mutated_request = DataOperationRequest(
        database_path=db_path,
        source_root=mutated_workload.source_root,
        source_year=mutated_spec.source_year,
    )
    mutated_identity = verify_loaded_bronze(
        mutated_request, run_raw_load(mutated_request), mutated_workload.expected
    )

    assert mutated_workload.expected.sum_loan_amount == (
        base_workload.expected.sum_loan_amount + 1000
    )
    assert mutated_identity != first_identity


def test_shared_oracle_rejects_corrupted_bronze_state(tmp_path: Path) -> None:
    """Oracle must fail if persisted Bronze rows diverge from source aggregates."""

    spec = WorkloadSpec(row_count=W0_CORRECTNESS_ROWS)
    prepared = build_synthetic_workload(spec, tmp_path / "source")
    request = DataOperationRequest(
        database_path=tmp_path / "db" / "corrupt.duckdb",
        source_root=prepared.source_root,
        source_year=spec.source_year,
    )
    result = run_raw_load(request)

    with DuckDBConnectionManager(request.database_path) as connection:
        connection.execute("DELETE FROM raw.hmda_loans WHERE rowid = 0")

    with pytest.raises(AssertionError):
        verify_loaded_bronze(request, result, prepared.expected)
