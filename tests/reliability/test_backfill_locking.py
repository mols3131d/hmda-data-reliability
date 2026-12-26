"""검증이 끝날 때까지 쓰기를 직렬화하고 잠금 실패 시 대상 변경을 막는다."""

from __future__ import annotations

import time
from collections.abc import Callable
from multiprocessing import get_context
from multiprocessing.synchronize import Event as ProcessEvent
from pathlib import Path
from threading import Event, Thread, current_thread
from typing import TextIO, cast

import duckdb
import pytest

import hmda_reliability.data_platform.duckdb as duckdb_module
import hmda_reliability.reliability.remediation.recovery.executor as recovery_executor
from hmda_reliability.data_platform.duckdb import DuckDBConnectionManager
from hmda_reliability.hmda_data import (
    HMDA_LOANS_TABLE,
    PartitionContentIdentity,
    load_hmda_loans_partition,
)
from hmda_reliability.hmda_data.errors import HMDAStalePartitionError
from hmda_reliability.reliability import (
    ApprovalGateError,
    ApprovalStatus,
    BackfillValidationError,
    ProfileSnapshotRequest,
    RecoveryProposal,
    execute_approved_backfill,
)
from tests.reliability.backfill_support import (
    _approval,
    _freshness_approval,
    _freshness_proposal_for_source,
    _freshness_request,
    _load_stale_freshness_target,
    _proposal_for_source,
    _request,
    _write_hmda_csv,
)


@pytest.mark.integration
@pytest.mark.parametrize("replay", [False, True])
def test_backfill_serializes_file_writer_through_profile_and_actual_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, replay: bool
) -> None:
    source_path = _write_hmda_csv(tmp_path)
    candidate_path, proposal = _freshness_proposal_for_source(
        source_path, tmp_path, source_year_type="VARCHAR"
    )
    proposal = RecoveryProposal.model_validate(
        {
            **proposal.model_dump(),
            "source_file": source_path.name,
            **{
                field: getattr(proposal, field).model_copy(
                    update={"source_file": source_path.name}
                )
                for field in (
                    "candidate_identity",
                    "approved_before_identity",
                    "expected_after_identity",
                )
            },
        }
    )
    request = _freshness_request(
        _freshness_approval(proposal), proposal, candidate_path
    ).model_copy(update={"source_file": source_path.name})
    writer_path = tmp_path / "writer.parquet"
    with DuckDBConnectionManager() as connection:
        connection.execute(
            "CREATE TABLE writer_candidate AS SELECT * REPLACE "
            "('02025'::VARCHAR AS source_year, 'file-b.csv' AS source_file_name) "
            "FROM read_parquet(?) LIMIT 1",
            [candidate_path.as_posix()],
        )
        connection.execute(
            "COPY writer_candidate TO ? (FORMAT PARQUET)", [writer_path.as_posix()]
        )
    database_path = tmp_path / "target.duckdb"
    writer_ready, writer_start, writer_at_lock, writer_done = (
        Event(),
        Event(),
        Event(),
        Event(),
    )
    writer_errors: list[Exception] = []
    observations: list[tuple[int, int]] = []
    actual_state_observations: list[int] = []
    original_flock = duckdb_module.fcntl.flock
    original_guard = recovery_executor.ensure_recovery_profile_population
    original_profile = recovery_executor.create_profile_snapshot
    original_identity = recovery_executor.partition_content_identity

    def observe_flock(file: TextIO, operation: int) -> None:
        if current_thread() is worker and operation == duckdb_module.fcntl.LOCK_EX:
            writer_at_lock.set()
        original_flock(file, operation)

    def write_other_file() -> None:
        try:
            with DuckDBConnectionManager(database_path) as writer_connection:
                writer_ready.set()
                assert writer_start.wait(5)
                load_hmda_loans_partition(
                    writer_connection,
                    [writer_path],
                    2025,
                    source_file="file-b.csv",
                    preserve_source_metadata=True,
                )
        except Exception as exc:
            writer_errors.append(exc)
        finally:
            writer_done.set()

    with DuckDBConnectionManager(database_path) as connection:
        _load_stale_freshness_target(connection, source_path)
        connection.execute("ALTER TABLE raw.hmda_loans ALTER source_year TYPE VARCHAR")
        if replay:
            connection.execute(
                "UPDATE raw.hmda_loans "
                "SET ingested_at = TIMESTAMPTZ '2026-08-15 09:00:00+00'"
            )

        def guard_with_writer(
            target: duckdb.DuckDBPyConnection, profile: ProfileSnapshotRequest
        ) -> None:
            original_guard(target, profile)
            if target is connection and not writer_start.is_set():
                writer_start.set()
                assert writer_at_lock.wait(5)
                assert not writer_done.wait(0.1)

        def capture_profile(
            target: duckdb.DuckDBPyConnection, profile: ProfileSnapshotRequest
        ) -> recovery_executor.ProfileSnapshot:
            snapshot = original_profile(target, profile)
            count = target.execute(
                "SELECT count(*) FROM raw.hmda_loans WHERE source_year = 2025"
            ).fetchone()
            assert count is not None
            observations.append((snapshot.row_count, count[0]))
            assert not writer_done.is_set()
            return snapshot

        def capture_identity(
            target: duckdb.DuckDBPyConnection,
            *,
            source_year: int,
            source_file: str | None = None,
            table_name: str = HMDA_LOANS_TABLE,
        ) -> PartitionContentIdentity:
            identity = original_identity(
                target,
                source_year=source_year,
                source_file=source_file,
                table_name=table_name,
            )
            if target is connection and recording and observations:
                assert not writer_done.is_set()
                count = target.execute(
                    "SELECT count(*) FROM raw.hmda_loans WHERE source_year = 2025"
                ).fetchone()
                assert count is not None
                actual_state_observations.append(count[0])
            return identity

        monkeypatch.setattr(duckdb_module.fcntl, "flock", observe_flock)
        monkeypatch.setattr(
            recovery_executor, "ensure_recovery_profile_population", guard_with_writer
        )
        monkeypatch.setattr(
            recovery_executor, "create_profile_snapshot", capture_profile
        )
        monkeypatch.setattr(
            recovery_executor, "partition_content_identity", capture_identity
        )
        worker = Thread(target=write_other_file, daemon=True)
        recording = True
        worker.start()
        try:
            assert writer_ready.wait(5)
            result = execute_approved_backfill(connection, request)
            recording = False
        finally:
            writer_start.set()
            worker.join(5)
        assert not worker.is_alive()
        assert writer_errors == []
        assert writer_done.is_set()
        assert observations == [(2, 2)]
        assert actual_state_observations == [2]
        assert result.approval_id == request.approval.approval_id
        assert result.actual_identity == proposal.expected_after_identity
        assert result.validation_passed and result.freshness_validation_passed
        assert result.mutation_state == (
            "already_recovered" if replay else "partition_changed"
        )
        assert connection.execute(
            "SELECT source_year, source_file_name FROM raw.hmda_loans "
            "WHERE source_file_name = 'file-b.csv'"
        ).fetchall() == [("02025", "file-b.csv")]
        before_replay = connection.execute("SELECT * FROM raw.hmda_loans").fetchall()
        with pytest.raises(ApprovalGateError, match="profile population"):
            execute_approved_backfill(connection, request)
        assert (
            connection.execute("SELECT * FROM raw.hmda_loans").fetchall()
            == before_replay
        )


@pytest.mark.integration
def test_backfill_closed_target_connection_preserves_typed_failure(
    tmp_path: Path,
) -> None:
    source_path = _write_hmda_csv(tmp_path)
    proposal = _proposal_for_source(source_path)
    request = _request(
        approval=_approval(ApprovalStatus.APPROVED, proposal=proposal),
        proposal=proposal,
        source_paths=(source_path,),
    )
    database_path = tmp_path / "target.duckdb"
    with DuckDBConnectionManager(database_path) as connection:
        load_hmda_loans_partition(connection, [source_path], 2025)
        before = connection.execute("SELECT * FROM raw.hmda_loans").fetchall()
        connection.close()
        with pytest.raises(BackfillValidationError) as error:
            execute_approved_backfill(connection, request)
        assert error.value.mutation_state is None
    with DuckDBConnectionManager(database_path) as connection:
        assert connection.execute("SELECT * FROM raw.hmda_loans").fetchall() == before


@pytest.mark.integration
def test_backfill_target_lock_failure_preserves_before_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source_path = _write_hmda_csv(tmp_path)
    candidate_path, proposal = _freshness_proposal_for_source(source_path, tmp_path)
    request = _freshness_request(
        _freshness_approval(proposal), proposal, candidate_path
    )
    database_path = tmp_path / "target.duckdb"
    original_flock = duckdb_module.fcntl.flock

    def fail_target_lock(file: TextIO, operation: int) -> None:
        if Path(file.name).name == f".{database_path.name}.mutation.lock":
            raise OSError("target lock unavailable")
        original_flock(file, operation)

    with DuckDBConnectionManager(database_path) as connection:
        _load_stale_freshness_target(connection, source_path)
        before = connection.execute("SELECT * FROM raw.hmda_loans").fetchall()
        monkeypatch.setattr(duckdb_module.fcntl, "flock", fail_target_lock)

        with pytest.raises(BackfillValidationError) as error:
            execute_approved_backfill(connection, request)

        assert error.value.mutation_state is None
        assert connection.execute("SELECT * FROM raw.hmda_loans").fetchall() == before


@pytest.mark.integration
def test_recovery_classifies_compare_and_replace_race_as_stale_approval(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Initial check 뒤 target이 바뀌면 stale approval로 분류한다."""

    source_path = _write_hmda_csv(tmp_path)
    proposal = _proposal_for_source(source_path)
    approval = _approval(ApprovalStatus.APPROVED, proposal=proposal)

    original_load = cast(
        Callable[..., int],
        recovery_executor.load_hmda_loans_partition,
    )
    load_journal: list[
        tuple[
            tuple[Path, ...],
            int,
            str,
            PartitionContentIdentity | None,
            bool,
        ]
    ] = []

    def raise_stale_on_target_load(*args: object, **kwargs: object) -> int:
        loaded_paths = tuple(
            Path(path) for path in cast(tuple[str | Path, ...], args[1])
        )
        source_year = cast(int, args[2])
        table_name = cast(str, kwargs.get("table_name", HMDA_LOANS_TABLE))
        expected_identity = cast(
            PartitionContentIdentity | None,
            kwargs.get("expected_identity"),
        )
        preserve_source_metadata = cast(
            bool,
            kwargs.get("preserve_source_metadata", False),
        )
        load_journal.append(
            (
                loaded_paths,
                source_year,
                table_name,
                expected_identity,
                preserve_source_metadata,
            )
        )
        if (
            loaded_paths[0].name == "approved-candidate.parquet"
            and expected_identity == proposal.approved_before_identity
        ):
            raise HMDAStalePartitionError("stale")
        return original_load(*args, **kwargs)

    monkeypatch.setattr(
        recovery_executor,
        "load_hmda_loans_partition",
        raise_stale_on_target_load,
    )

    with (
        DuckDBConnectionManager() as connection,
        pytest.raises(ApprovalGateError, match="새 validation과 approval") as error,
    ):
        execute_approved_backfill(
            connection,
            _request(
                approval=approval,
                proposal=proposal,
                source_paths=(source_path,),
            ),
        )

    assert error.value.reason == "stale_target"
    assert isinstance(error.value.__cause__, HMDAStalePartitionError)
    candidate_staging_calls = [
        entry
        for entry in load_journal
        if entry[0] == (source_path,) and entry[3] is None
    ]
    target_overwrite_calls = [
        entry
        for entry in load_journal
        if (
            entry[0][0].name == "approved-candidate.parquet"
            and entry[3] == proposal.approved_before_identity
        )
    ]
    assert candidate_staging_calls
    assert all(
        entry[1:3] == (2025, HMDA_LOANS_TABLE) for entry in candidate_staging_calls
    )
    assert all(entry[4] is False for entry in candidate_staging_calls)
    assert len(target_overwrite_calls) == 1
    assert target_overwrite_calls[0][1:3] == (2025, HMDA_LOANS_TABLE)
    assert target_overwrite_calls[0][4] is True


def _hold_backfill_target_lock(
    database_path: Path,
    locked_event: ProcessEvent,
) -> None:
    with (
        duckdb_module.database_mutation_lock(database_path),
        DuckDBConnectionManager(database_path) as connection,
    ):
        connection.execute("CREATE TABLE IF NOT EXISTS holder_probe (id INTEGER)")
        locked_event.set()
        time.sleep(0.3)


@pytest.mark.component
def test_path_backfill_locks_before_opening_database(tmp_path: Path) -> None:
    """Path 대상 backfill은 lock 실패 시 DB 파일을 생성하거나 열지 않는다."""

    source_path = _write_hmda_csv(tmp_path)
    proposal = _proposal_for_source(source_path)
    request = _request(
        approval=_approval(ApprovalStatus.APPROVED, proposal=proposal),
        proposal=proposal,
        source_paths=(source_path,),
    )
    database_path = tmp_path / "db" / "target.duckdb"
    lock_path = database_path.with_name(f".{database_path.name}.mutation.lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path.mkdir()

    with pytest.raises(BackfillValidationError, match="mutation lock") as raised:
        execute_approved_backfill(database_path, request)

    assert raised.value.mutation_state is None
    assert not database_path.exists()


@pytest.mark.integration
def test_path_backfill_waits_for_synthetic_lock_and_db_holder(
    tmp_path: Path,
) -> None:
    """선행 프로세스가 lock과 DuckDB를 점유 중이어도 대기 후 복구·replay한다."""

    source_path = _write_hmda_csv(tmp_path)
    proposal = _proposal_for_source(source_path)
    request = _request(
        approval=_approval(ApprovalStatus.APPROVED, proposal=proposal),
        proposal=proposal,
        source_paths=(source_path,),
    )
    database_path = tmp_path / "db" / "target.duckdb"
    with DuckDBConnectionManager(database_path) as connection:
        connection.execute("SELECT 1")

    ctx = get_context("spawn")
    locked_event = ctx.Event()
    holder = ctx.Process(
        target=_hold_backfill_target_lock,
        args=(database_path, locked_event),
    )
    holder.start()
    try:
        assert locked_event.wait(timeout=10)
        recovery = execute_approved_backfill(database_path, request)
        holder.join(timeout=10)
        assert holder.exitcode == 0
    finally:
        if holder.is_alive():
            holder.kill()
            holder.join(timeout=2)
        holder.close()

    replay = execute_approved_backfill(database_path, request)
    assert recovery.mutation_state == "partition_changed"
    assert recovery.validation_passed
    assert replay.mutation_state == "already_recovered"
    assert replay.validation_passed
