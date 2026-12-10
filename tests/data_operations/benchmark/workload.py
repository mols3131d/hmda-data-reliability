"""Deterministic synthetic HMDA workload builder, shared oracle, and load adapter.

Contract:
    - Generates reproducible synthetic Parquet files using integer arithmetic only.
    - Computes reference aggregates independently in pure Python without DuckDB.
    - Validates loaded Bronze state via a fresh read-only connection and
      ``partition_content_identity``.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from hmda_reliability.data_operations import (
    DataOperationRequest,
    RawLoadResult,
    load_raw_data,
)
from hmda_reliability.data_platform.duckdb import DuckDBConnectionManager
from hmda_reliability.data_platform.sql import (
    qualify_table_name,
    quote_string_literal,
)
from hmda_reliability.hmda_data import (
    PartitionContentIdentity,
    partition_content_identity,
)

W0_ID = "raw-load-small"
W0_DEFAULT_SEED = 17
W0_DEFAULT_SOURCE_YEAR = 2025
W0_CORRECTNESS_ROWS = 1_000
W0_BENCHMARK_ROWS = 50_000

_STATES: tuple[str, ...] = ("CA", "TX", "NY", "FL", "IL")
_COUNTIES: dict[str, tuple[str, str]] = {
    "CA": ("06037", "06073"),
    "TX": ("48113", "48201"),
    "NY": ("36061", "36047"),
    "FL": ("12086", "12011"),
    "IL": ("17031", "17043"),
}
_LOAN_PURPOSES: tuple[int, ...] = (1, 1, 31, 32, 4)
_ACTION_TAKENS: tuple[int, ...] = (1, 1, 2, 3, 1)


@dataclass(frozen=True)
class WorkloadSpec:
    """Parameters defining a deterministic synthetic HMDA workload."""

    workload_id: str = W0_ID
    row_count: int = W0_CORRECTNESS_ROWS
    seed: int = W0_DEFAULT_SEED
    source_year: int = W0_DEFAULT_SOURCE_YEAR
    mutate_first_row: bool = False

    def __post_init__(self) -> None:
        if not self.workload_id.strip():
            raise ValueError("workload_id must not be empty")
        if self.row_count < 1:
            raise ValueError("row_count must be positive")
        if self.seed < 0:
            raise ValueError("seed must be non-negative")
        if not (2000 <= self.source_year <= 2100):
            raise ValueError("source_year must be within [2000, 2100]")

    @property
    def filename(self) -> str:
        """Return a source filename whose leading 4-digit token is ``source_year``."""
        suffix = "_mutated" if self.mutate_first_row else ""
        return (
            f"hmda_{self.source_year}_{self.workload_id}"
            f"_seed{self.seed}_n{self.row_count}{suffix}.parquet"
        )


@dataclass(frozen=True)
class WorkloadAggregate:
    """Order-independent numeric and categorical summary for oracle checks."""

    row_count: int
    sum_loan_amount: int
    sum_income: int
    state_counts: dict[str, int]
    source_year: int


@dataclass(frozen=True)
class PreparedWorkload:
    """Materialized synthetic Parquet file and its pure-Python reference oracle."""

    spec: WorkloadSpec
    source_root: Path
    source_path: Path
    source_bytes: int
    expected: WorkloadAggregate


def compute_reference_aggregate(spec: WorkloadSpec) -> WorkloadAggregate:
    """Compute exact expected aggregates in pure Python independently of DuckDB."""

    sum_loan_amount = 0
    sum_income = 0
    state_counts: Counter[str] = Counter()

    for i in range(spec.row_count):
        state = _STATES[(i + spec.seed) % len(_STATES)]
        state_counts[state] += 1
        loan_amount = 50_000 + (((i * 7919 + spec.seed * 104729) % 950) * 1000)
        if spec.mutate_first_row and i == 0:
            loan_amount += 1000
        income = 30 + ((i * 3571 + spec.seed * 12997) % 470)
        sum_loan_amount += loan_amount
        sum_income += income

    return WorkloadAggregate(
        row_count=spec.row_count,
        sum_loan_amount=sum_loan_amount,
        sum_income=sum_income,
        state_counts=dict(sorted(state_counts.items())),
        source_year=spec.source_year,
    )


def _case_sql(expr: str, mapping: list[tuple[str, str]]) -> str:
    clauses = " ".join(f"WHEN {cond} THEN {val}" for cond, val in mapping)
    return f"CASE {expr} {clauses} END"


def build_synthetic_workload(spec: WorkloadSpec, source_root: Path) -> PreparedWorkload:
    """Generate a deterministic Parquet source file and pair it with its oracle."""

    source_root.mkdir(parents=True, exist_ok=True)
    source_path = source_root / spec.filename
    expected = compute_reference_aggregate(spec)

    state_expr = _case_sql(
        "((i + ?) % 5)",
        [(str(idx), f"'{state}'") for idx, state in enumerate(_STATES)],
    )
    county_expr = _case_sql(
        "(((i + ?) % 5) * 2 + (CASE WHEN ((i + ?) % 10) < 5 THEN 0 ELSE 1 END))",
        [
            (str(idx * 2 + c_idx), f"'{county}'")
            for idx, state in enumerate(_STATES)
            for c_idx, county in enumerate(_COUNTIES[state])
        ],
    )
    purpose_expr = _case_sql(
        "(((i * 3) + ?) % 5)",
        [(str(idx), str(val)) for idx, val in enumerate(_LOAN_PURPOSES)],
    )
    action_expr = _case_sql(
        "(((i * 7) + ?) % 5)",
        [(str(idx), str(val)) for idx, val in enumerate(_ACTION_TAKENS)],
    )
    mutation_delta = 1000 if spec.mutate_first_row else 0
    loan_amount_expr = (
        "CAST(50000 + (((i * 7919 + ? * 104729) % 950) * 1000) "
        "+ (CASE WHEN i = 0 THEN ? ELSE 0 END) AS BIGINT)"
    )
    income_expr = "CAST(30 + ((i * 3571 + ? * 12997) % 470) AS BIGINT)"

    query = f"""
        SELECT
            CAST(? AS INTEGER) AS activity_year,
            {state_expr} AS state_code,
            {county_expr} AS county_code,
            CAST({purpose_expr} AS INTEGER) AS loan_purpose,
            CAST({action_expr} AS INTEGER) AS action_taken,
            {loan_amount_expr} AS loan_amount,
            {income_expr} AS income
        FROM range(?) AS t(i)
    """
    params: list[object] = [
        spec.source_year,
        spec.seed,
        spec.seed,
        spec.seed,
        spec.seed,
        spec.seed,
        spec.seed,
        mutation_delta,
        spec.seed,
        spec.row_count,
    ]
    with DuckDBConnectionManager() as connection:
        connection.execute(
            f"COPY ({query}) TO {quote_string_literal(source_path.as_posix())} "
            "(FORMAT PARQUET)",
            params,
        )

    return PreparedWorkload(
        spec=spec,
        source_root=source_root,
        source_path=source_path,
        source_bytes=source_path.stat().st_size,
        expected=expected,
    )


def read_source_aggregate(source_path: Path, source_year: int) -> WorkloadAggregate:
    """Read aggregates directly from the generated Parquet source for sanity check."""

    with DuckDBConnectionManager() as connection:
        summary = connection.execute(
            """
            SELECT
                COUNT(*),
                CAST(SUM(loan_amount) AS BIGINT),
                CAST(SUM(income) AS BIGINT),
                MIN(activity_year),
                MAX(activity_year)
            FROM read_parquet(?)
            """,
            [source_path.as_posix()],
        ).fetchone()
        state_rows = connection.execute(
            """
            SELECT state_code, COUNT(*)
            FROM read_parquet(?)
            GROUP BY state_code
            ORDER BY state_code
            """,
            [source_path.as_posix()],
        ).fetchall()

    assert summary is not None
    row_count, sum_loan_amount, sum_income, min_year, max_year = summary
    assert min_year == source_year
    assert max_year == source_year
    return WorkloadAggregate(
        row_count=int(row_count),
        sum_loan_amount=int(sum_loan_amount),
        sum_income=int(sum_income),
        state_counts={str(state): int(count) for state, count in state_rows},
        source_year=source_year,
    )


def run_raw_load(request: DataOperationRequest) -> RawLoadResult:
    """Single-seam adapter invoking the public ``load_raw_data`` boundary."""

    return load_raw_data(request)


def verify_loaded_bronze(
    request: DataOperationRequest,
    result: RawLoadResult,
    expected: WorkloadAggregate,
) -> PartitionContentIdentity:
    """Verify loaded Bronze state via a fresh read-only connection against expected."""

    assert result.database_path == request.database_path
    assert result.source_root == request.source_root
    assert result.source_year == request.source_year
    assert result.source_file == request.source_file
    assert result.hmda_loans_row_count == expected.row_count

    qualified_table = qualify_table_name(request.raw_table_name)
    with DuckDBConnectionManager(request.database_path, read_only=True) as connection:
        summary = connection.execute(
            f"""
            SELECT
                COUNT(*),
                CAST(SUM(loan_amount) AS BIGINT),
                CAST(SUM(income) AS BIGINT),
                MIN(activity_year),
                MAX(activity_year),
                MIN(source_year),
                MAX(source_year)
            FROM {qualified_table}
            WHERE source_year = ?
            """,
            [request.source_year],
        ).fetchone()
        total_table_row = connection.execute(
            f"SELECT COUNT(*) FROM {qualified_table}"
        ).fetchone()
        state_rows = connection.execute(
            f"""
            SELECT state_code, COUNT(*)
            FROM {qualified_table}
            WHERE source_year = ?
            GROUP BY state_code
            ORDER BY state_code
            """,
            [request.source_year],
        ).fetchall()
        identity = partition_content_identity(
            connection,
            source_year=request.source_year,
            source_file=request.source_file,
            table_name=request.raw_table_name,
        )

    assert summary is not None
    assert total_table_row is not None
    (
        row_count,
        sum_loan_amount,
        sum_income,
        min_activity_year,
        max_activity_year,
        min_source_year,
        max_source_year,
    ) = summary
    assert int(total_table_row[0]) == expected.row_count
    assert int(row_count) == expected.row_count
    assert int(sum_loan_amount) == expected.sum_loan_amount
    assert int(sum_income) == expected.sum_income
    assert int(min_activity_year) == expected.source_year
    assert int(max_activity_year) == expected.source_year
    assert int(min_source_year) == expected.source_year
    assert int(max_source_year) == expected.source_year
    actual_states = {str(state): int(count) for state, count in state_rows}
    assert actual_states == expected.state_counts
    assert identity.row_count == expected.row_count
    return identity


def cleanup_database_files(database_path: Path) -> None:
    """Remove per-round temporary DuckDB, WAL, and mutation lock files."""

    wal_path = Path(f"{database_path}.wal")
    lock_path = database_path.with_name(f".{database_path.name}.mutation.lock")
    for path in (database_path, wal_path, lock_path):
        path.unlink(missing_ok=True)


def duckdb_runtime_settings() -> dict[str, str]:
    """Read default DuckDB thread and memory_limit settings for benchmark metadata."""

    with DuckDBConnectionManager() as connection:
        row = connection.execute(
            "SELECT current_setting('threads'), current_setting('memory_limit')"
        ).fetchone()
    assert row is not None
    return {
        "duckdb_threads": str(row[0]),
        "duckdb_memory_limit": str(row[1]),
    }
