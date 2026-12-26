"""첫 파티션 적재 거부 직후의 카탈로그와 같은 대상에 재시도한 결과를 검증한다."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import duckdb
import pytest

from hmda_reliability.data_platform.duckdb import DuckDBConnectionManager
from hmda_reliability.hmda_data import load_hmda_loans_partition
from hmda_reliability.hmda_data.errors import (
    HMDADataLoadError,
    HMDADataValidationError,
)

pytestmark = pytest.mark.component


def _assert_target_absent(connection: duckdb.DuckDBPyConnection, schema: str) -> None:
    target = connection.execute(
        "SELECT table_name FROM information_schema.tables "
        "WHERE table_schema = ? AND table_name = 'hmda_loans'",
        [schema],
    ).fetchone()
    assert target is None


def _assert_first_load_retry(
    database_path: Path, hmda_csv_path: Path, hmda_parquet_path: Path
) -> None:
    with DuckDBConnectionManager(database_path, read_only=True) as connection:
        _assert_target_absent(connection, "raw")

    row_count = load_hmda_loans_partition(
        database_path, [hmda_csv_path, hmda_parquet_path], 2025
    )
    with DuckDBConnectionManager(database_path, read_only=True) as connection:
        rows = connection.execute(
            "SELECT source_year, source_file_name, loan_amount, income "
            "FROM raw.hmda_loans ORDER BY loan_amount"
        ).fetchall()

    assert rows == [
        (2025, hmda_csv_path.name, 350000, 120),
        (2025, hmda_csv_path.name, 420000, 95),
    ]
    assert row_count == len(rows)


def test_first_partition_load_retries_after_missing_column(
    tmp_path: Path, hmda_csv_path: Path, hmda_parquet_path: Path
) -> None:
    database_path = tmp_path / "hmda.duckdb"
    missing = tmp_path / "missing_2025.csv"
    missing.write_text(
        "activity_year,loan_purpose,action_taken,loan_amount,state_code,county_code\n"
        "2025,1,1,350000,CA,06001\n",
        encoding="utf-8",
    )

    with pytest.raises(HMDADataValidationError) as raised:
        load_hmda_loans_partition(database_path, [missing], 2025)

    assert raised.value.context["missing_columns"] == ["income"]
    _assert_first_load_retry(database_path, hmda_csv_path, hmda_parquet_path)


def test_first_partition_load_retries_after_malformed_row(
    tmp_path: Path, hmda_csv_path: Path, hmda_parquet_path: Path
) -> None:
    database_path = tmp_path / "hmda.duckdb"
    malformed = tmp_path / "malformed_2025.csv"
    # DuckDB가 형식을 추론한 뒤 실제 행을 읽을 때 실패하도록 표본 뒤에 둔다.
    header, row, _ = hmda_csv_path.read_text(encoding="utf-8").splitlines()
    malformed.write_text(
        f"{header}\n" + f"{row}\n" * 210_000 + f"{row},unexpected\n",
        encoding="utf-8",
    )

    with pytest.raises(HMDADataLoadError) as raised:
        load_hmda_loans_partition(database_path, [malformed], 2025)

    assert isinstance(raised.value.__cause__, duckdb.InvalidInputException)
    _assert_first_load_retry(database_path, hmda_csv_path, hmda_parquet_path)


def test_first_partition_load_retries_after_empty_partition(
    tmp_path: Path, hmda_csv_path: Path, hmda_parquet_path: Path
) -> None:
    database_path = tmp_path / "hmda.duckdb"

    with pytest.raises(HMDADataLoadError, match="적재할 행이 없습니다"):
        load_hmda_loans_partition(database_path, [hmda_parquet_path], 2025)

    _assert_first_load_retry(database_path, hmda_csv_path, hmda_parquet_path)


def test_first_partition_retry_preserves_candidate_metadata_in_custom_schema(
    tmp_path: Path,
) -> None:
    incomplete = tmp_path / "incomplete.parquet"
    approved = tmp_path / "approved.parquet"
    approved_at = datetime(2026, 8, 15, 9, tzinfo=UTC)
    with DuckDBConnectionManager() as connection:
        connection.execute(
            """
            CREATE TEMP TABLE candidate AS
            SELECT 2025 AS activity_year, 1 AS loan_purpose, 1 AS action_taken,
                   350000 AS loan_amount, 120 AS income, 'CA' AS state_code,
                   '06001' AS county_code, 'input/loans.csv' AS source_file,
                   'loans.csv' AS source_file_name, 2025 AS source_year,
                   ? AS ingested_at
            """,
            [approved_at],
        )
        connection.execute(
            "COPY (SELECT * EXCLUDE (ingested_at) FROM candidate) "
            "TO ? (FORMAT PARQUET)",
            [incomplete.as_posix()],
        )
        connection.execute(
            "COPY candidate TO ? (FORMAT PARQUET)", [approved.as_posix()]
        )

        with pytest.raises(HMDADataLoadError, match="provenance") as raised:
            load_hmda_loans_partition(
                connection,
                [incomplete],
                2025,
                table_name="bronze.hmda_loans",
                preserve_source_metadata=True,
            )

        assert raised.value.context["missing_metadata"] == ["ingested_at"]
        _assert_target_absent(connection, "bronze")

        row_count = load_hmda_loans_partition(
            connection,
            [approved],
            2025,
            table_name="bronze.hmda_loans",
            preserve_source_metadata=True,
        )
        rows = connection.execute(
            "SELECT source_file, source_file_name, source_year, ingested_at "
            "FROM bronze.hmda_loans"
        ).fetchall()

    assert row_count == 1
    assert rows == [("input/loans.csv", "loans.csv", 2025, approved_at)]
