"""잠금 해제, 연결 종료, 임시 파일 정리에 실패해도 복구 상태를 보존한다."""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TextIO

import duckdb
import pytest

import hmda_reliability.data_platform.duckdb as duckdb_module
import hmda_reliability.reliability.remediation.recovery.executor as recovery_executor
from hmda_reliability.data_platform.duckdb import DuckDBConnectionManager
from hmda_reliability.hmda_data import partition_content_identity
from hmda_reliability.reliability import (
    ApprovalStatus,
    BackfillValidationError,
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
