"""Approval 기반 backfill validation 테스트."""

from __future__ import annotations

import time
from collections.abc import Callable, Generator
from contextlib import contextmanager
from datetime import UTC, datetime
from multiprocessing import get_context
from multiprocessing.synchronize import Event as ProcessEvent
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread, current_thread
from typing import TextIO, cast

import duckdb
import pytest
from pydantic import ValidationError

import hmda_reliability.data_platform.duckdb as duckdb_module
import hmda_reliability.reliability.remediation.recovery.executor as recovery_executor
from hmda_reliability.data_platform.duckdb import DuckDBConnectionManager
from hmda_reliability.hmda_data import (
    HMDA_LOANS_TABLE,
    PartitionContentIdentity,
    load_hmda_loans_partition,
    partition_content_identity,
    partition_max_ingested_at,
)
from hmda_reliability.hmda_data.errors import HMDAStalePartitionError
from hmda_reliability.reliability import (
    Approval,
    ApprovalGateError,
    ApprovalStatus,
    ApprovedBackfillRequest,
    BackfillValidationError,
    ProfileSnapshotRequest,
    RecoveryProposal,
    execute_approved_backfill,
)


@pytest.mark.component
def test_pending_approval_blocks_before_source_access(tmp_path: Path) -> None:
    """미승인 요청은 source 파일을 보기 전에 차단된다."""

    missing_source = tmp_path / "missing.csv"

    with (
        DuckDBConnectionManager() as connection,
        pytest.raises(ApprovalGateError, match="승인되지 않은 backfill"),
    ):
        execute_approved_backfill(
            connection,
            _request(
                approval=_approval(ApprovalStatus.PENDING),
                source_paths=(missing_source,),
            ),
        )


@pytest.mark.component
def test_approval_without_backfill_actions_is_rejected(tmp_path: Path) -> None:
    """다른 action 승인을 partition overwrite에 재사용하지 못하게 한다."""

    approval = _approval(ApprovalStatus.APPROVED).model_copy(
        update={"requested_actions": ["inspect_source"]}
    )

    with (
        DuckDBConnectionManager() as connection,
        pytest.raises(ApprovalGateError, match="action"),
    ):
        execute_approved_backfill(
            connection,
            _request(
                approval=approval,
                source_paths=(tmp_path / "missing.csv",),
            ),
        )


@pytest.mark.unit
def test_approved_action_set_is_immutable() -> None:
    """승인 이후 action scope를 nested mutation으로 바꿀 수 없다."""

    approval = _approval(ApprovalStatus.APPROVED)

    with pytest.raises(AttributeError):
        cast(list[str], approval.requested_actions).append("delete_partition")

    assert approval.requested_actions == (
        "overwrite_partition",
        "rerun_profile_snapshot",
    )


@pytest.mark.component
def test_approval_gate_revalidates_model_copy_updates(tmp_path: Path) -> None:
    """Pydantic copy로 validator를 우회한 approval은 실행 경계에서 거부한다."""

    proposal = _proposal()
    approval = _approval(ApprovalStatus.PENDING).model_copy(
        update={
            "status": ApprovalStatus.APPROVED,
            "requested_actions": [
                "overwrite_partition",
                "rerun_profile_snapshot",
            ],
            "recovery_proposal": proposal,
        }
    )
    request = _request(
        approval=_approval(ApprovalStatus.APPROVED, proposal=proposal),
        proposal=proposal,
        source_paths=(tmp_path / "missing.csv",),
    ).model_copy(update={"approval": approval})

    with (
        DuckDBConnectionManager() as connection,
        pytest.raises(ApprovalGateError, match="contract"),
    ):
        execute_approved_backfill(connection, request)


@pytest.mark.component
def test_mismatched_recovery_proposal_is_rejected_before_source_access(
    tmp_path: Path,
) -> None:
    """Approval과 request의 exact proposal이 다르면 source 접근 전에 차단한다."""

    approval = _approval(ApprovalStatus.APPROVED)
    mismatched = _proposal().model_copy(update={"dbt_projection_id": "dbt:other"})
    with (
        DuckDBConnectionManager() as connection,
        pytest.raises(ApprovalGateError, match="proposal"),
    ):
        execute_approved_backfill(
            connection,
            _request(
                approval=approval,
                proposal=mismatched,
                source_paths=(tmp_path / "missing.csv",),
            ),
        )


@pytest.mark.component
@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("table_name", "raw.other_loans"),
        ("source_year", 2024),
        ("source_file", "other.csv"),
    ],
)
def test_mismatched_request_scope_is_rejected_before_source_access(
    tmp_path: Path, field: str, value: str | int
) -> None:
    request = _request(
        approval=_approval(ApprovalStatus.APPROVED),
        source_paths=(tmp_path / "missing.csv",),
    )
    payload = request.model_dump()
    payload[field] = value
    if field == "table_name":
        payload["profile_request"]["table_name"] = value
    elif field == "source_year":
        payload["profile_request"]["partition"] = value
    mismatched = ApprovedBackfillRequest.model_validate(payload)

    with (
        DuckDBConnectionManager() as connection,
        pytest.raises(ApprovalGateError, match="target scope"),
    ):
        execute_approved_backfill(connection, mismatched)


@pytest.mark.integration
@pytest.mark.parametrize("partition_column", ["activity_year", "source_year"])
def test_approved_backfill_overwrites_partition_and_rebuilds_profile(
    tmp_path: Path,
    partition_column: str,
) -> None:
    """승인된 backfill은 source_year overwrite 후 profile snapshot을 재생성한다."""

    source_path = _write_hmda_csv(tmp_path)

    proposal = _proposal_for_source(source_path)
    approval = _approval(ApprovalStatus.APPROVED, proposal=proposal)
    with DuckDBConnectionManager() as connection:
        result = execute_approved_backfill(
            connection,
            _request(
                approval=approval,
                proposal=proposal,
                source_paths=(source_path,),
                partition_column=partition_column,
            ),
        )

        row = connection.execute(
            """
            SELECT count(*), count(DISTINCT action_taken)
            FROM raw.hmda_loans
            WHERE activity_year = 2025
            """
        ).fetchone()

    assert row == (2, 2)
    assert result.row_count == 2
    assert result.profile_snapshot.row_count == 2
    assert result.profile_snapshot.partition == "2025"
    assert result.validation_passed
    assert result.actual_identity == proposal.expected_after_identity
    assert result.mutation_state == "partition_changed"
    assert result.reconciliation_action == "overwrite_partition"
    assert result.approved_before_freshness is None
    assert result.expected_after_freshness_at is None
    assert result.actual_freshness is None
    assert result.freshness_validation_passed is None
    assert result.executed_actions == [
        "overwrite_partition",
        "rerun_profile_snapshot",
    ]


@pytest.mark.integration
@pytest.mark.parametrize("replay", [False, True])
def test_backfill_rejects_unrelated_profile_discriminator_without_mutation(
    tmp_path: Path, replay: bool
) -> None:
    source_path = _write_hmda_csv(tmp_path)
    proposal = _proposal_for_source(source_path)
    request = _request(
        approval=_approval(ApprovalStatus.APPROVED, proposal=proposal),
        proposal=proposal,
        source_paths=(source_path,),
    )
    request = request.model_copy(
        update={
            "profile_request": request.profile_request.model_copy(
                update={"partition_column": "income"}
            )
        }
    )
    with DuckDBConnectionManager() as connection:
        load_hmda_loans_partition(connection, [source_path], 2025)
        if not replay:
            connection.execute("DELETE FROM raw.hmda_loans")
        before = connection.execute("SELECT * FROM raw.hmda_loans").fetchall()

        with pytest.raises(ApprovalGateError, match="profile"):
            execute_approved_backfill(connection, request)

        assert connection.execute("SELECT * FROM raw.hmda_loans").fetchall() == before


@pytest.mark.integration
def test_backfill_profile_uses_approved_year_when_activity_year_differs(
    tmp_path: Path,
) -> None:
    source_path = _write_hmda_csv(tmp_path)
    source_path.write_text(source_path.read_text().replace("2025,", "2024,"))
    proposal = _proposal_for_source(source_path)
    request = _request(
        approval=_approval(ApprovalStatus.APPROVED, proposal=proposal),
        proposal=proposal,
        source_paths=(source_path,),
    )
    with DuckDBConnectionManager() as connection:
        result = execute_approved_backfill(connection, request)
        assert connection.execute(
            "SELECT count(*) FROM raw.hmda_loans WHERE source_year = 2025"
        ).fetchone() == (2,)
        assert connection.execute(
            "SELECT count(*) FROM raw.hmda_loans WHERE activity_year = 2025"
        ).fetchone() == (0,)

    assert result.validation_passed
    assert result.profile_snapshot.row_count == 2


@pytest.mark.integration
def test_file_backfill_keeps_year_profile_and_other_file_content(
    tmp_path: Path,
) -> None:
    source_path = _write_hmda_csv(tmp_path)
    sentinel_path = tmp_path / "sentinel_2025.csv"
    sentinel_path.write_text(
        "activity_year,loan_purpose,action_taken,loan_amount,income,state_code,county_code\n"
        "2025,1,1,700000,80,CA,06001\n"
    )
    with DuckDBConnectionManager() as candidate:
        load_hmda_loans_partition(candidate, [source_path], 2025)
        expected = partition_content_identity(
            candidate, source_year=2025, source_file=source_path.name
        )
    with DuckDBConnectionManager() as connection:
        load_hmda_loans_partition(connection, [sentinel_path], 2025)
        before = partition_content_identity(
            connection, source_year=2025, source_file=source_path.name
        )
        sentinel_before = connection.execute(
            "SELECT * FROM raw.hmda_loans WHERE source_file_name = ?",
            [sentinel_path.name],
        ).fetchall()
        proposal = RecoveryProposal.model_validate(
            {
                **_proposal().model_dump(),
                "source_file": source_path.name,
                "candidate_identity": expected,
                "approved_before_identity": before,
                "expected_after_identity": expected,
            }
        )
        request = _request(
            approval=_approval(ApprovalStatus.APPROVED, proposal=proposal),
            proposal=proposal,
            source_paths=(source_path,),
        ).model_copy(update={"source_file": source_path.name})

        result = execute_approved_backfill(connection, request)
        replay = execute_approved_backfill(connection, request)

        assert (
            connection.execute(
                "SELECT * FROM raw.hmda_loans WHERE source_file_name = ?",
                [sentinel_path.name],
            ).fetchall()
            == sentinel_before
        )
    assert result.row_count == 2
    assert result.profile_snapshot.row_count == 3
    assert result.validation_passed
    assert replay.profile_snapshot.row_count == 3
    assert replay.reconciliation_action == "resume_verification"


@pytest.mark.integration
def test_recovery_resumes_verification_without_repeating_overwrite(
    tmp_path: Path,
) -> None:
    """Expected-after target은 overwrite 없이 downstream verification만 재개한다."""

    source_path = _write_hmda_csv(tmp_path)
    proposal = _proposal_for_source(source_path)
    approval = _approval(ApprovalStatus.APPROVED, proposal=proposal)
    with DuckDBConnectionManager() as connection:
        load_hmda_loans_partition(connection, [source_path], 2025)
        result = execute_approved_backfill(
            connection,
            _request(approval=approval, proposal=proposal, source_paths=(source_path,)),
        )

    assert result.mutation_state == "already_recovered"
    assert result.reconciliation_action == "resume_verification"
    assert result.executed_actions == ["rerun_profile_snapshot"]


@pytest.mark.integration
def test_recovery_blocks_diverged_target_without_mutation(tmp_path: Path) -> None:
    """Approved before/after 어느 쪽도 아닌 target은 새 approval을 요구한다."""

    source_path = _write_hmda_csv(tmp_path)
    proposal = _proposal_for_source(source_path)
    approval = _approval(ApprovalStatus.APPROVED, proposal=proposal)
    with DuckDBConnectionManager() as connection:
        load_hmda_loans_partition(connection, [source_path], 2025)
        connection.execute("UPDATE raw.hmda_loans SET income = income + 1")
        diverged = partition_content_identity(connection, source_year=2025)

        with pytest.raises(ApprovalGateError, match="diverged"):
            execute_approved_backfill(
                connection,
                _request(
                    approval=approval,
                    proposal=proposal,
                    source_paths=(source_path,),
                ),
            )
        after = partition_content_identity(connection, source_year=2025)

    assert after == diverged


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
@pytest.mark.parametrize("replay", [False, True])
def test_backfill_unlock_failure_preserves_completed_result_and_can_replay(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, replay: bool
) -> None:
    source_path = _write_hmda_csv(tmp_path)
    candidate_path, proposal = _freshness_proposal_for_source(source_path, tmp_path)
    request = _freshness_request(
        _freshness_approval(proposal), proposal, candidate_path
    )
    database_path = tmp_path / "target.duckdb"
    original_flock = duckdb_module.fcntl.flock

    def fail_target_unlock(file: TextIO, operation: int) -> None:
        if (
            Path(file.name).name == f".{database_path.name}.mutation.lock"
            and operation == duckdb_module.fcntl.LOCK_UN
        ):
            raise OSError("target unlock failed")
        original_flock(file, operation)

    with DuckDBConnectionManager(database_path) as connection:
        _load_stale_freshness_target(connection, source_path)
        if replay:
            connection.execute(
                "UPDATE raw.hmda_loans "
                "SET ingested_at = TIMESTAMPTZ '2026-08-15 09:00:00+00'"
            )
        with monkeypatch.context() as faults:
            faults.setattr(duckdb_module.fcntl, "flock", fail_target_unlock)
            with pytest.raises(BackfillValidationError) as error:
                execute_approved_backfill(connection, request)

        assert error.value.mutation_state == (
            "already_recovered" if replay else "partition_changed"
        )
        assert error.value.reconciliation_action == "resume_verification"
        assert error.value.context["actual_identity"] == (
            proposal.expected_after_identity.model_dump(mode="json")
        )
        assert error.value.context["validation_passed"] is True
        assert error.value.context["freshness_validation_passed"] is True
        assert error.value.context["profile_snapshot"]["row_count"] == 2
        assert error.value.context["actual_freshness"]["freshness_at"] == (
            "2026-08-15T09:00:00Z"
        )
        resumed = execute_approved_backfill(connection, request)

    assert resumed.mutation_state == "already_recovered"
    assert resumed.validation_passed and resumed.freshness_validation_passed


@pytest.mark.integration
@pytest.mark.parametrize("replay", [False, True])
def test_freshness_backfill_rejects_profile_population_mismatch_without_mutation(
    tmp_path: Path, replay: bool
) -> None:
    source_path = _write_hmda_csv(tmp_path)
    candidate_path, proposal = _freshness_proposal_for_source(
        source_path, tmp_path, source_year_type="DECIMAL(6,1)"
    )
    request = _freshness_request(
        _freshness_approval(proposal), proposal, candidate_path
    )
    with DuckDBConnectionManager() as connection:
        _load_stale_freshness_target(connection, source_path)
        connection.execute(
            "ALTER TABLE raw.hmda_loans ALTER source_year TYPE DECIMAL(6,1)"
        )
        if replay:
            connection.execute(
                "UPDATE raw.hmda_loans "
                "SET ingested_at = TIMESTAMPTZ '2026-08-15 09:00:00+00'"
            )
        before = connection.execute("SELECT * FROM raw.hmda_loans").fetchall()
        assert connection.execute(
            "SELECT count(*) FROM raw.hmda_loans WHERE source_year = 2025"
        ).fetchone() == (2,)
        assert connection.execute(
            "SELECT count(*) FROM raw.hmda_loans "
            "WHERE CAST(source_year AS VARCHAR) = '2025'"
        ).fetchone() == (0,)

        with pytest.raises(ApprovalGateError, match="profile population"):
            execute_approved_backfill(connection, request)

        assert connection.execute("SELECT * FROM raw.hmda_loans").fetchall() == before


@pytest.mark.integration
@pytest.mark.parametrize("replay", [False, True])
def test_freshness_backfill_accepts_equivalent_decimal_profile_population(
    tmp_path: Path, replay: bool
) -> None:
    source_path = _write_hmda_csv(tmp_path)
    candidate_path, proposal = _freshness_proposal_for_source(
        source_path, tmp_path, source_year_type="DECIMAL(6,0)"
    )
    request = _freshness_request(
        _freshness_approval(proposal), proposal, candidate_path
    )
    with DuckDBConnectionManager() as connection:
        _load_stale_freshness_target(connection, source_path)
        connection.execute(
            "ALTER TABLE raw.hmda_loans ALTER source_year TYPE DECIMAL(6,0)"
        )
        if replay:
            connection.execute(
                "UPDATE raw.hmda_loans "
                "SET ingested_at = TIMESTAMPTZ '2026-08-15 09:00:00+00'"
            )

        result = execute_approved_backfill(connection, request)

    assert result.validation_passed
    assert result.freshness_validation_passed
    assert result.profile_snapshot.row_count == 2


@pytest.mark.integration
def test_backfill_rejects_integer_candidate_for_empty_decimal_target(
    tmp_path: Path,
) -> None:
    source_path = _write_hmda_csv(tmp_path)
    proposal = _proposal_for_source(source_path)
    request = _request(
        approval=_approval(ApprovalStatus.APPROVED, proposal=proposal),
        proposal=proposal,
        source_paths=(source_path,),
    )
    with DuckDBConnectionManager() as connection:
        load_hmda_loans_partition(connection, [source_path], 2025)
        connection.execute("DELETE FROM raw.hmda_loans")
        connection.execute(
            "ALTER TABLE raw.hmda_loans ALTER source_year TYPE DECIMAL(6,1)"
        )
        schema_before = connection.execute("DESCRIBE raw.hmda_loans").fetchall()

        with pytest.raises(BackfillValidationError) as error:
            execute_approved_backfill(connection, request)

        assert error.value.mutation_state is None
        assert connection.execute("SELECT * FROM raw.hmda_loans").fetchall() == []
        assert connection.execute("DESCRIBE raw.hmda_loans").fetchall() == schema_before


@pytest.mark.integration
def test_freshness_recovery_changes_equal_content_stale_state(tmp_path: Path) -> None:
    source_path = _write_hmda_csv(tmp_path)
    candidate_path, proposal = _freshness_proposal_for_source(source_path, tmp_path)
    approval = _freshness_approval(proposal)

    with DuckDBConnectionManager() as connection:
        _load_stale_freshness_target(connection, source_path)
        before_identity = partition_content_identity(connection, source_year=2025)

        result = execute_approved_backfill(
            connection,
            _freshness_request(approval, proposal, candidate_path),
        )
        after_identity = partition_content_identity(connection, source_year=2025)

    assert before_identity == after_identity == proposal.expected_after_identity
    assert result.mutation_state == "partition_changed"
    assert result.validation_passed
    assert result.freshness_validation_passed
    assert proposal.freshness_binding is not None
    assert (
        result.approved_before_freshness == proposal.freshness_binding.approved_before
    )
    assert result.expected_after_freshness_at == datetime(2026, 8, 15, 9, 0, tzinfo=UTC)
    assert result.actual_freshness is not None
    assert result.actual_freshness.freshness_at == result.expected_after_freshness_at


@pytest.mark.integration
def test_freshness_recovery_rejects_candidate_timestamp_mismatch(
    tmp_path: Path,
) -> None:
    source_path = _write_hmda_csv(tmp_path)
    candidate_path, proposal = _freshness_proposal_for_source(source_path, tmp_path)
    approval = _freshness_approval(proposal)
    with DuckDBConnectionManager() as candidate:
        candidate.execute(
            """
            CREATE TABLE candidate AS
            SELECT * REPLACE (
                TIMESTAMPTZ '2026-08-15 08:59:00+00' AS ingested_at
            )
            FROM read_parquet(?)
            """,
            [candidate_path.as_posix()],
        )
        candidate_path.unlink()
        candidate.execute(
            "COPY candidate TO ? (FORMAT PARQUET)",
            [candidate_path.as_posix()],
        )

    with DuckDBConnectionManager() as connection:
        _load_stale_freshness_target(connection, source_path)
        before_freshness = partition_max_ingested_at(connection, source_year=2025)

        with pytest.raises(ApprovalGateError, match="candidate.*freshness"):
            execute_approved_backfill(
                connection,
                _freshness_request(approval, proposal, candidate_path),
            )
        after_freshness = partition_max_ingested_at(connection, source_year=2025)

    assert after_freshness == before_freshness


@pytest.mark.integration
def test_freshness_recovery_rejects_unavailable_candidate(tmp_path: Path) -> None:
    source_path = _write_hmda_csv(tmp_path)
    candidate_path, proposal = _freshness_proposal_for_source(source_path, tmp_path)
    approval = _freshness_approval(proposal)
    with DuckDBConnectionManager() as candidate:
        candidate.execute(
            """
            CREATE TABLE candidate AS
            SELECT * REPLACE (NULL::TIMESTAMPTZ AS ingested_at)
            FROM read_parquet(?)
            """,
            [candidate_path.as_posix()],
        )
        candidate_path.unlink()
        candidate.execute(
            "COPY candidate TO ? (FORMAT PARQUET)",
            [candidate_path.as_posix()],
        )

    with DuckDBConnectionManager() as connection:
        _load_stale_freshness_target(connection, source_path)
        before_freshness = partition_max_ingested_at(connection, source_year=2025)

        with pytest.raises(ApprovalGateError, match="candidate freshness"):
            execute_approved_backfill(
                connection,
                _freshness_request(approval, proposal, candidate_path),
            )
        after_freshness = partition_max_ingested_at(connection, source_year=2025)

    assert after_freshness == before_freshness


@pytest.mark.integration
def test_freshness_replay_blocks_expired_expected_state(tmp_path: Path) -> None:
    source_path = _write_hmda_csv(tmp_path)
    candidate_path, proposal = _freshness_proposal_for_source(source_path, tmp_path)
    approval = _freshness_approval(proposal)

    with DuckDBConnectionManager() as connection:
        _load_stale_freshness_target(connection, source_path)
        request = _freshness_request(approval, proposal, candidate_path)
        execute_approved_backfill(connection, request)
        expired_request = request.model_copy(
            update={
                "profile_request": request.profile_request.model_copy(
                    update={"observed_at": datetime(2026, 8, 15, 10, 0, tzinfo=UTC)}
                )
            }
        )

        with pytest.raises(ApprovalGateError, match="freshness|새 validation"):
            execute_approved_backfill(connection, expired_request)
        after_freshness = partition_max_ingested_at(connection, source_year=2025)

    assert after_freshness == datetime(2026, 8, 15, 9, 0, tzinfo=UTC)


@pytest.mark.integration
def test_freshness_recovery_transaction_gate_blocks_temporal_race(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    source_path = _write_hmda_csv(tmp_path)
    candidate_path, proposal = _freshness_proposal_for_source(source_path, tmp_path)
    approval = _freshness_approval(proposal)
    original_load = cast(
        Callable[..., int],
        recovery_executor.load_hmda_loans_partition,
    )

    def drift_before_target_transaction(*args: object, **kwargs: object) -> int:
        if kwargs.get("expected_max_ingested_at") is not None:
            connection = cast(duckdb.DuckDBPyConnection, args[0])
            connection.execute(
                """
                UPDATE raw.hmda_loans
                SET ingested_at = TIMESTAMPTZ '2026-08-15 07:30:00+00'
                WHERE source_year = 2025
                """
            )
        return original_load(*args, **kwargs)

    monkeypatch.setattr(
        recovery_executor,
        "load_hmda_loans_partition",
        drift_before_target_transaction,
    )

    with DuckDBConnectionManager() as connection:
        _load_stale_freshness_target(connection, source_path)
        with pytest.raises(ApprovalGateError, match="새 validation과 approval"):
            execute_approved_backfill(
                connection,
                _freshness_request(approval, proposal, candidate_path),
            )
        after_freshness = partition_max_ingested_at(connection, source_year=2025)

    assert after_freshness == datetime(2026, 8, 15, 7, 30, tzinfo=UTC)


@pytest.mark.integration
def test_freshness_profile_failure_preserves_temporal_evidence(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    source_path = _write_hmda_csv(tmp_path)
    candidate_path, proposal = _freshness_proposal_for_source(source_path, tmp_path)
    approval = _freshness_approval(proposal)

    def fail_profile(*args: object, **kwargs: object) -> None:
        raise recovery_executor.ProfileSnapshotError("freshness profile failed")

    monkeypatch.setattr(recovery_executor, "create_profile_snapshot", fail_profile)

    with (
        DuckDBConnectionManager() as connection,
        pytest.raises(BackfillValidationError) as error,
    ):
        _load_stale_freshness_target(connection, source_path)
        execute_approved_backfill(
            connection,
            _freshness_request(approval, proposal, candidate_path),
        )

    assert error.value.mutation_state == "partition_changed"
    assert error.value.reconciliation_action == "resume_verification"
    assert error.value.context["actual_freshness_at"] == "2026-08-15T09:00:00+00:00"
    assert error.value.context["expected_after_freshness_at"] == (
        "2026-08-15T09:00:00+00:00"
    )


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
        pytest.raises(ApprovalGateError, match="새 validation과 approval"),
    ):
        execute_approved_backfill(
            connection,
            _request(
                approval=approval,
                proposal=proposal,
                source_paths=(source_path,),
            ),
        )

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


@pytest.mark.integration
def test_recovery_uses_approved_staged_source_when_original_changes(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Source 검증 뒤 원본이 바뀌어도 target에는 승인된 staged content만 쓴다."""

    source_path = _write_hmda_csv(tmp_path)
    proposal = _proposal_for_source(source_path)
    approval = _approval(ApprovalStatus.APPROVED, proposal=proposal)
    original_identity = cast(
        Callable[..., PartitionContentIdentity],
        recovery_executor.partition_content_identity,
    )
    identity_count = 0

    def replace_original_after_source_identity(*args: object, **kwargs: object):
        nonlocal identity_count
        identity = original_identity(*args, **kwargs)
        identity_count += 1
        if identity_count == 1:
            source_path.write_text(
                source_path.read_text(encoding="utf-8").replace("120,CA", "121,CA"),
                encoding="utf-8",
            )
        return identity

    monkeypatch.setattr(
        recovery_executor,
        "partition_content_identity",
        replace_original_after_source_identity,
    )

    with DuckDBConnectionManager() as connection:
        result = execute_approved_backfill(
            connection,
            _request(
                approval=approval,
                proposal=proposal,
                source_paths=(source_path,),
            ),
        )

    assert result.validation_passed
    assert result.actual_identity == proposal.expected_after_identity


@pytest.mark.component
def test_recovery_wraps_staging_source_failure(tmp_path: Path) -> None:
    """Approved source staging 실패도 recovery domain error로 반환한다."""

    source_path = _write_hmda_csv(tmp_path)
    proposal = _proposal_for_source(source_path)
    approval = _approval(ApprovalStatus.APPROVED, proposal=proposal)
    source_path.unlink()

    with (
        DuckDBConnectionManager() as connection,
        pytest.raises(BackfillValidationError, match="backfill validation"),
    ):
        execute_approved_backfill(
            connection,
            _request(
                approval=approval,
                proposal=proposal,
                source_paths=(source_path,),
            ),
        )


@pytest.mark.integration
def test_profile_failure_preserves_post_mutation_recovery_state(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Partition commit 후 profile 실패도 resume 가능한 상태로 반환한다."""

    source_path = _write_hmda_csv(tmp_path)
    proposal = _proposal_for_source(source_path)
    approval = _approval(ApprovalStatus.APPROVED, proposal=proposal)
    original_profile_builder = recovery_executor.create_profile_snapshot

    def fail_profile(*args: object, **kwargs: object) -> None:
        raise recovery_executor.ProfileSnapshotError("profile failed")

    monkeypatch.setattr(recovery_executor, "create_profile_snapshot", fail_profile)

    with DuckDBConnectionManager() as connection:
        with pytest.raises(BackfillValidationError) as error:
            execute_approved_backfill(
                connection,
                _request(
                    approval=approval,
                    proposal=proposal,
                    source_paths=(source_path,),
                ),
            )
        monkeypatch.setattr(
            recovery_executor,
            "create_profile_snapshot",
            original_profile_builder,
        )
        retry = execute_approved_backfill(
            connection,
            _request(approval=approval, proposal=proposal, source_paths=(source_path,)),
        )

    assert error.value.mutation_state == "partition_changed"
    assert error.value.reconciliation_action == "resume_verification"
    assert error.value.context["profile_error"] == "profile failed"
    assert error.value.context["actual_identity"]["row_count"] == 2
    assert retry.mutation_state == "already_recovered"
    assert retry.reconciliation_action == "resume_verification"


@pytest.mark.integration
def test_profile_failure_reports_diverged_post_mutation_state(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Profile 실패 시 실제 target이 diverged면 새 approval을 요구한다."""

    source_path = _write_hmda_csv(tmp_path)
    proposal = _proposal_for_source(source_path)
    approval = _approval(ApprovalStatus.APPROVED, proposal=proposal)

    def diverge_then_fail_profile(*args: object, **kwargs: object) -> None:
        connection = cast(duckdb.DuckDBPyConnection, args[0])
        connection.execute("UPDATE raw.hmda_loans SET income = income + 1")
        raise recovery_executor.ProfileSnapshotError("profile failed")

    monkeypatch.setattr(
        recovery_executor,
        "create_profile_snapshot",
        diverge_then_fail_profile,
    )

    with (
        DuckDBConnectionManager() as connection,
        pytest.raises(BackfillValidationError) as error,
    ):
        execute_approved_backfill(
            connection,
            _request(approval=approval, proposal=proposal, source_paths=(source_path,)),
        )

    assert error.value.mutation_state == "diverged_after_profile_failure"
    assert error.value.reconciliation_action == "request_new_validation_and_approval"
    assert error.value.context["execution_mutation_state"] == "partition_changed"


@pytest.mark.component
def test_recovery_wraps_staging_directory_failure(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Approved recovery의 staging directory 생성 실패도 domain error로 반환한다."""

    source_path = _write_hmda_csv(tmp_path)
    proposal = _proposal_for_source(source_path)
    approval = _approval(ApprovalStatus.APPROVED, proposal=proposal)

    def fail_temporary_directory(*args: object, **kwargs: object) -> None:
        raise OSError("cannot create staging directory")

    monkeypatch.setattr(
        recovery_executor,
        "TemporaryDirectory",
        fail_temporary_directory,
    )

    with (
        DuckDBConnectionManager() as connection,
        pytest.raises(BackfillValidationError, match="backfill validation"),
    ):
        execute_approved_backfill(
            connection,
            _request(
                approval=approval,
                proposal=proposal,
                source_paths=(source_path,),
            ),
        )


@pytest.mark.component
@pytest.mark.parametrize("target_state", ["before", "after"])
@pytest.mark.parametrize("profile_fails", [False, True])
def test_backfill_preserves_committed_state_on_staging_cleanup_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    target_state: str,
    profile_fails: bool,
) -> None:
    source_path = _write_hmda_csv(tmp_path)
    proposal = _proposal_for_source(source_path)
    request = _request(
        approval=_approval(ApprovalStatus.APPROVED, proposal=proposal),
        proposal=proposal,
        source_paths=(source_path,),
    )
    database_path = tmp_path / "target.duckdb"

    @contextmanager
    def fail_staging_cleanup() -> Generator[str]:
        try:
            with TemporaryDirectory(dir=tmp_path) as directory:
                yield directory
        finally:
            raise OSError("injected staging cleanup failure")

    def fail_profile(*args: object, **kwargs: object) -> None:
        raise recovery_executor.ProfileSnapshotError("profile failed")

    with DuckDBConnectionManager(database_path) as connection:
        if target_state == "after":
            execute_approved_backfill(connection, request)
        with monkeypatch.context() as faults:
            faults.setattr(
                recovery_executor, "TemporaryDirectory", fail_staging_cleanup
            )
            if profile_fails:
                faults.setattr(
                    recovery_executor, "create_profile_snapshot", fail_profile
                )
            with pytest.raises(BackfillValidationError) as error:
                execute_approved_backfill(connection, request)

    with DuckDBConnectionManager(database_path) as connection:
        actual = partition_content_identity(connection, source_year=2025)
        assert actual == proposal.expected_after_identity
        assert error.value.mutation_state == (
            "partition_changed" if target_state == "before" else "already_recovered"
        )
        assert error.value.reconciliation_action == "resume_verification"
        assert error.value.context["actual_identity"] == actual.model_dump(mode="json")
        assert error.value.context["expected_after_identity"] == (
            proposal.expected_after_identity.model_dump(mode="json")
        )
        assert (
            error.value.context["cleanup_error"] == "injected staging cleanup failure"
        )
        assert isinstance(error.value.__cause__, OSError)
        replay = execute_approved_backfill(connection, request)

    assert replay.mutation_state == "already_recovered"
    assert replay.executed_actions == ["rerun_profile_snapshot"]


@pytest.mark.integration
def test_equal_count_content_mismatch_is_rejected_before_target_mutation(
    tmp_path: Path,
) -> None:
    """승인한 candidate와 다른 source는 target 변경 전에 차단한다."""

    approved_source = _write_hmda_csv(tmp_path)
    mismatched_source = tmp_path / "year_2025_mismatched.csv"
    mismatched_source.write_text(
        approved_source.read_text(encoding="utf-8").replace("120,CA", "121,CA"),
        encoding="utf-8",
    )
    proposal = _proposal_for_source(approved_source)
    approval = _approval(ApprovalStatus.APPROVED, proposal=proposal)

    with DuckDBConnectionManager() as connection:
        before = partition_content_identity(connection, source_year=2025)
        with pytest.raises(ApprovalGateError, match="candidate"):
            execute_approved_backfill(
                connection,
                _request(
                    approval=approval,
                    proposal=proposal,
                    source_paths=(mismatched_source,),
                ),
            )
        after = partition_content_identity(connection, source_year=2025)

    assert before == proposal.approved_before_identity
    assert after == before


@pytest.mark.unit
def test_backfill_request_rejects_non_path_source_items() -> None:
    """source_paths 원소 타입 오류를 Pydantic validation error로 반환한다."""

    with pytest.raises(ValidationError, match="source_paths"):
        ApprovedBackfillRequest.model_validate(
            {
                "approval": _approval(ApprovalStatus.PENDING),
                "source_paths": [object()],
                "source_year": 2025,
                "profile_request": ProfileSnapshotRequest(
                    asset_name=HMDA_LOANS_TABLE,
                    table_name=HMDA_LOANS_TABLE,
                    partition_column="activity_year",
                    partition=2025,
                ),
            }
        )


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


@pytest.mark.integration
@pytest.mark.parametrize("replay", [False, True])
@pytest.mark.parametrize("failure", ["unlock", "close"])
def test_path_backfill_cleanup_failure_preserves_completed_result_and_can_replay(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    replay: bool,
    failure: str,
) -> None:
    """Path 대상 backfill은 close/unlock 실패 시 완료 결과를 보존한다."""

    source_path = _write_hmda_csv(tmp_path)
    candidate_path, proposal = _freshness_proposal_for_source(source_path, tmp_path)
    request = _freshness_request(
        _freshness_approval(proposal), proposal, candidate_path
    )
    database_path = tmp_path / "target.duckdb"
    with DuckDBConnectionManager(database_path) as connection:
        _load_stale_freshness_target(connection, source_path)
        if replay:
            connection.execute(
                "UPDATE raw.hmda_loans "
                "SET ingested_at = TIMESTAMPTZ '2026-08-15 09:00:00+00'"
            )

    original_flock = duckdb_module.fcntl.flock

    def fail_target_unlock(file: TextIO, operation: int) -> None:
        if (
            Path(file.name).name == f".{database_path.name}.mutation.lock"
            and operation == duckdb_module.fcntl.LOCK_UN
        ):
            raise OSError("target unlock failed")
        original_flock(file, operation)

    @contextmanager
    def fail_target_close(
        database_path: Path,
    ) -> Generator[duckdb.DuckDBPyConnection]:
        with DuckDBConnectionManager(database_path) as connection:
            yield connection
        raise duckdb.IOException("target close failed")

    with monkeypatch.context() as faults:
        if failure == "close":
            faults.setattr(
                recovery_executor, "DuckDBConnectionManager", fail_target_close
            )
        else:
            faults.setattr(duckdb_module.fcntl, "flock", fail_target_unlock)
        with pytest.raises(BackfillValidationError) as error:
            execute_approved_backfill(database_path, request)

    assert error.value.mutation_state == (
        "already_recovered" if replay else "partition_changed"
    )
    assert error.value.reconciliation_action == "resume_verification"
    assert error.value.context["validation_passed"] is True
    assert error.value.context["freshness_validation_passed"] is True
    if failure == "close":
        assert isinstance(error.value.__cause__, duckdb.IOException)
    else:
        assert isinstance(error.value.__cause__, duckdb_module.DuckDBMutationLockError)

    resumed = execute_approved_backfill(database_path, request)
    assert resumed.mutation_state == "already_recovered"
    assert resumed.validation_passed and resumed.freshness_validation_passed


def _request(
    *,
    approval: Approval,
    proposal: RecoveryProposal | None = None,
    source_paths: tuple[Path, ...],
    source_year: int = 2025,
    partition_column: str = "activity_year",
) -> ApprovedBackfillRequest:
    return ApprovedBackfillRequest(
        approval=approval,
        proposal=proposal or approval.recovery_proposal or _proposal(),
        source_paths=source_paths,
        source_year=source_year,
        profile_request=ProfileSnapshotRequest(
            asset_name=HMDA_LOANS_TABLE,
            table_name=HMDA_LOANS_TABLE,
            partition_column=partition_column,
            partition=source_year,
            profile_columns=("loan_amount", "income"),
            observed_at=datetime(2026, 6, 10, 0, 0, tzinfo=UTC),
        ),
    )


def _approval(
    status: ApprovalStatus,
    *,
    proposal: RecoveryProposal | None = None,
) -> Approval:
    requested_at = datetime(2026, 6, 10, 0, 0, tzinfo=UTC)
    if status is ApprovalStatus.APPROVED:
        return Approval(
            approval_id=f"approval_{status}",
            incident_id="inc_volume_drop_2025",
            status=status,
            requested_by="data-platform",
            requested_at=requested_at,
            approved_by="data-owner",
            approved_at=requested_at,
            requested_actions=["overwrite_partition", "rerun_profile_snapshot"],
            recovery_proposal=proposal or _proposal(),
        )
    return Approval(
        approval_id=f"approval_{status}",
        incident_id="inc_volume_drop_2025",
        status=status,
        requested_by="data-platform",
        requested_at=requested_at,
        requested_actions=["prepare_partition_backfill"],
    )


def _proposal() -> RecoveryProposal:
    before = PartitionContentIdentity(
        table_name=HMDA_LOANS_TABLE,
        source_year=2025,
        row_count=0,
        digest="sha256-v1:before",
    )
    expected = PartitionContentIdentity(
        table_name=HMDA_LOANS_TABLE,
        source_year=2025,
        row_count=2,
        digest="sha256-v1:expected",
    )
    return RecoveryProposal(
        proposal_id="recovery_volume_drop_2025",
        incident_id="inc_volume_drop_2025",
        incident_type="volume_drop",
        table_name=HMDA_LOANS_TABLE,
        source_year=2025,
        candidate_identity=expected,
        approved_before_identity=before,
        expected_after_identity=expected,
        validation_evidence_refs=("candidate-content", "candidate-dbt"),
        dbt_projection_id="dbt:candidate",
        target_actions=("overwrite_partition", "rerun_profile_snapshot"),
    )


def _proposal_for_source(source_path: Path) -> RecoveryProposal:
    with DuckDBConnectionManager() as connection:
        load_hmda_loans_partition(connection, [source_path], 2025)
        expected = partition_content_identity(connection, source_year=2025)
    before = PartitionContentIdentity(
        table_name=HMDA_LOANS_TABLE,
        source_year=2025,
        row_count=0,
        digest="sha256-v1:"
        + "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    )
    return RecoveryProposal(
        proposal_id="recovery_volume_drop_2025",
        incident_id="inc_volume_drop_2025",
        incident_type="volume_drop",
        table_name=HMDA_LOANS_TABLE,
        source_year=2025,
        candidate_identity=expected,
        approved_before_identity=before,
        expected_after_identity=expected,
        validation_evidence_refs=("candidate-content", "candidate-dbt"),
        dbt_projection_id="dbt:candidate",
        target_actions=("overwrite_partition", "rerun_profile_snapshot"),
    )


def _freshness_proposal_for_source(
    source_path: Path,
    tmp_path: Path,
    *,
    source_year_type: str | None = None,
) -> tuple[Path, RecoveryProposal]:
    candidate_database_path = tmp_path / "freshness-candidate.duckdb"
    candidate_path = tmp_path / "freshness-candidate.parquet"
    candidate_at = datetime(2026, 8, 15, 9, 0, tzinfo=UTC)
    with DuckDBConnectionManager(candidate_database_path) as connection:
        load_hmda_loans_partition(connection, [source_path], 2025)
        if source_year_type is not None:
            connection.execute(
                f"ALTER TABLE raw.hmda_loans ALTER source_year TYPE {source_year_type}"
            )
        connection.execute(
            "UPDATE raw.hmda_loans SET ingested_at = ? WHERE source_year = 2025",
            [candidate_at],
        )
        identity = partition_content_identity(connection, source_year=2025)
        connection.execute(
            "COPY raw.hmda_loans TO ? (FORMAT PARQUET)",
            [candidate_path.as_posix()],
        )
    proposal = RecoveryProposal(
        proposal_id="recovery_freshness_delay_2025",
        incident_id="inc_freshness_delay_2025",
        incident_type="freshness_delay",
        table_name=HMDA_LOANS_TABLE,
        source_year=2025,
        candidate_identity=identity,
        approved_before_identity=identity,
        expected_after_identity=identity,
        validation_evidence_refs=("candidate-content", "candidate-freshness"),
        dbt_projection_id="dbt:candidate",
        target_actions=("overwrite_partition", "rerun_profile_snapshot"),
        freshness_binding={
            "approved_before": {
                "freshness_status": "measured",
                "freshness_at": datetime(2026, 8, 15, 7, 0, tzinfo=UTC),
                "observed_at": datetime(2026, 8, 15, 9, 0, tzinfo=UTC),
            },
            "expected_after_freshness_at": candidate_at,
            "max_age_minutes": 60,
        },
    )
    return candidate_path, proposal


def _freshness_approval(proposal: RecoveryProposal) -> Approval:
    approved_at = datetime(2026, 8, 15, 9, 0, tzinfo=UTC)
    return Approval(
        approval_id="approval_freshness_delay_2025",
        incident_id=proposal.incident_id,
        status=ApprovalStatus.APPROVED,
        requested_by="data-platform",
        requested_at=approved_at,
        approved_by="data-owner",
        approved_at=approved_at,
        requested_actions=("overwrite_partition", "rerun_profile_snapshot"),
        recovery_proposal=proposal,
    )


def _freshness_request(
    approval: Approval,
    proposal: RecoveryProposal,
    candidate_path: Path,
) -> ApprovedBackfillRequest:
    return ApprovedBackfillRequest(
        approval=approval,
        proposal=proposal,
        source_paths=(candidate_path,),
        source_year=2025,
        profile_request=ProfileSnapshotRequest(
            asset_name=HMDA_LOANS_TABLE,
            table_name=HMDA_LOANS_TABLE,
            partition_column="activity_year",
            partition=2025,
            profile_columns=("loan_amount", "income"),
            freshness_column="ingested_at",
            observed_at=datetime(2026, 8, 15, 9, 30, tzinfo=UTC),
        ),
    )


def _load_stale_freshness_target(
    connection: duckdb.DuckDBPyConnection,
    source_path: Path,
) -> None:
    load_hmda_loans_partition(connection, [source_path], 2025)
    connection.execute(
        "UPDATE raw.hmda_loans SET ingested_at = TIMESTAMPTZ '2026-08-15 07:00:00+00'"
    )


def _write_hmda_csv(tmp_path: Path) -> Path:
    path = tmp_path / "year_2025.csv"
    path.write_text(
        "\n".join(
            [
                "activity_year,loan_purpose,action_taken,loan_amount,income,state_code,county_code",
                "2025,1,1,350000,120,CA,06001",
                "2025,31,3,420000,95,NY,36061",
            ]
        ),
        encoding="utf-8",
    )
    return path
