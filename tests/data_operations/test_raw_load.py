"""Raw load stage와 프로세스 간 DuckDB mutation lock 직렬화를 검증한다."""

from __future__ import annotations

import time
from multiprocessing import get_context
from multiprocessing.synchronize import Event as ProcessEvent
from pathlib import Path

import duckdb
import pytest

from hmda_reliability.data_operations import DataOperationRequest, load_raw_data
from hmda_reliability.data_platform.duckdb import (
    DuckDBConnectionManager,
    DuckDBMutationLockError,
    database_mutation_lock,
)
from hmda_reliability.hmda_data.errors import HMDADataLoadError


def _write_hmda_csv(source_root: Path, filename: str, rows: list[str]) -> Path:
    source_root.mkdir(parents=True, exist_ok=True)
    path = source_root / filename
    header = (
        "activity_year,loan_purpose,action_taken,loan_amount,income,"
        "state_code,county_code"
    )
    path.write_text("\n".join([header, *rows]), encoding="utf-8")
    return path


def _hold_locked_database(
    database_path: Path,
    locked_event: ProcessEvent,
) -> None:
    with (
        database_mutation_lock(database_path),
        DuckDBConnectionManager(database_path) as connection,
    ):
        connection.execute("CREATE TABLE IF NOT EXISTS raw_holder (id INTEGER)")
        locked_event.set()
        time.sleep(0.3)


@pytest.mark.component
def test_load_raw_data_fails_on_lock_without_opening_database(tmp_path: Path) -> None:
    """Mutation lock 실패 시 DB 파일을 생성하거나 열지 않고 domain error로 종료한다."""

    source_root = tmp_path / "sources"
    _write_hmda_csv(
        source_root,
        "year_2025.csv",
        ["2025,1,1,100000,80,CA,06001"],
    )
    database_path = tmp_path / "db" / "hmda.duckdb"
    lock_path = database_path.with_name(f".{database_path.name}.mutation.lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path.mkdir()

    request = DataOperationRequest(
        database_path=database_path,
        source_root=source_root,
        source_year=2025,
    )

    with pytest.raises(HMDADataLoadError, match="mutation lock") as raised:
        load_raw_data(request)

    assert isinstance(raised.value.__cause__, DuckDBMutationLockError)
    assert not database_path.exists()


@pytest.mark.integration
def test_load_raw_data_waits_for_synthetic_lock_and_db_holder(
    tmp_path: Path,
) -> None:
    """선행 프로세스가 lock과 DuckDB를 점유 중이어도 대기 후 정상 적재한다."""

    source_root = tmp_path / "sources"
    _write_hmda_csv(
        source_root,
        "year_2025.csv",
        ["2025,1,1,100000,80,CA,06001", "2025,1,1,200000,90,NY,36061"],
    )
    database_path = tmp_path / "db" / "hmda.duckdb"
    request = DataOperationRequest(
        database_path=database_path,
        source_root=source_root,
        source_year=2025,
    )

    ctx = get_context("spawn")
    locked_event = ctx.Event()
    holder = ctx.Process(
        target=_hold_locked_database,
        args=(database_path, locked_event),
    )
    holder.start()
    try:
        assert locked_event.wait(timeout=10)
        result = load_raw_data(request)
        holder.join(timeout=10)
        assert holder.exitcode == 0
    finally:
        if holder.is_alive():
            holder.kill()
            holder.join(timeout=2)
        holder.close()

    assert result.hmda_loans_row_count == 2


@pytest.mark.component
def test_raw_load_rolls_back_failed_insert_and_allows_retry(tmp_path: Path) -> None:
    source_root = tmp_path / "sources"
    database_path = tmp_path / "hmda.duckdb"
    request = DataOperationRequest(
        database_path=database_path, source_root=source_root, source_year=2025
    )
    filename = "year_2025.csv"
    _write_hmda_csv(source_root, filename, ["2025,1,1,100000,80,CA,06001"])
    load_raw_data(request)
    select = "SELECT * FROM raw.hmda_loans ORDER BY source_year"
    with DuckDBConnectionManager(database_path) as connection:
        connection.execute(
            "INSERT INTO raw.hmda_loans (source_year, loan_amount) "
            "VALUES (2024, 200000)"
        )
        connection.execute(
            "CREATE UNIQUE INDEX unique_loan_amount ON raw.hmda_loans (loan_amount)"
        )
        before = connection.execute(select).fetchall()

    _write_hmda_csv(source_root, filename, ["2025,1,1,200000,90,CA,06001"])
    with pytest.raises(HMDADataLoadError, match="파티션 적재") as raised:
        load_raw_data(request)

    assert isinstance(raised.value.__cause__, duckdb.ConstraintException)
    with DuckDBConnectionManager(database_path, read_only=True) as connection:
        assert connection.execute(select).fetchall() == before

    _write_hmda_csv(source_root, filename, ["2025,1,1,300000,90,CA,06001"])
    assert load_raw_data(request).hmda_loans_row_count == 1
    with DuckDBConnectionManager(database_path, read_only=True) as connection:
        assert connection.execute(
            "SELECT source_year, loan_amount, income FROM raw.hmda_loans "
            "ORDER BY source_year"
        ).fetchall() == [(2024, 200000, None), (2025, 300000, 90)]
