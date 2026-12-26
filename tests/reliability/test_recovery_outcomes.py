"""백필 실패 시 이번 호출의 쓰기와 다시 관측한 대상 상태를 구분한다."""

from collections.abc import Generator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import duckdb
import pytest

from hmda_reliability.data_platform.duckdb import database_mutation_lock
from hmda_reliability.data_platform.sql import quote_string_literal
from hmda_reliability.hmda_data import (
    partition_content_identity,
    partition_max_ingested_at,
)
from hmda_reliability.reliability import (
    ApprovalGateError,
    BackfillValidationError,
    execute_approved_backfill,
)
from hmda_reliability.reliability.errors import ProfileSnapshotError
from hmda_reliability.reliability.remediation.recovery import executor
from tests.reliability.backfill_support import (
    _freshness_approval,
    _freshness_proposal_for_source,
    _freshness_request,
    _load_stale_freshness_target,
    _write_hmda_csv,
)


@pytest.mark.integration
@pytest.mark.parametrize("replay", [False, True])
@pytest.mark.parametrize("failure", ["profile", "identity", "profile_and_cleanup"])
def test_lost_connection_keeps_completed_backfill_evidence(
    tmp_path: Path,
    replay: bool,
    failure: str,
) -> None:
    source = _write_hmda_csv(tmp_path)
    candidate, proposal = _freshness_proposal_for_source(source, tmp_path)
    request = _freshness_request(_freshness_approval(proposal), proposal, candidate)
    database = tmp_path / "target.duckdb"
    with duckdb.connect(database) as connection:
        _load_stale_freshness_target(connection, source)
    if replay:
        execute_approved_backfill(database, request)

    profile = executor.create_profile_snapshot

    def lose_connection(connection: duckdb.DuckDBPyConnection, profile_request):
        if failure != "identity":
            connection.close()
            raise ProfileSnapshotError("profile disconnected")
        snapshot = profile(connection, profile_request)
        connection.close()
        return snapshot

    with (
        patch.object(
            executor,
            "TemporaryDirectory",
            _fail_cleanup if failure == "profile_and_cleanup" else TemporaryDirectory,
        ),
        patch.object(executor, "create_profile_snapshot", lose_connection),
        pytest.raises(BackfillValidationError) as error,
    ):
        execute_approved_backfill(database, request)

    with duckdb.connect(database, read_only=True) as reader:
        assert (
            partition_content_identity(reader, source_year=2025)
            == proposal.expected_after_identity
        )
        assert partition_max_ingested_at(reader, source_year=2025) == datetime(
            2026, 8, 15, 9, tzinfo=UTC
        )
    assert error.value.mutation_state == (
        "already_recovered" if replay else "partition_changed"
    )
    assert error.value.reconciliation_action == "resume_verification"
    assert error.value.context["target_state"] == "unavailable"
    assert error.value.context["actual_identity"] is None
    assert error.value.context["state_error"]
    if failure != "identity":
        assert error.value.context["profile_error"] == "profile disconnected"
        if failure == "profile_and_cleanup":
            assert error.value.context["cleanup_error"] == "staging cleanup failed"
            assert isinstance(error.value.__cause__, OSError)
        else:
            assert isinstance(error.value.__cause__, ProfileSnapshotError)
    else:
        assert error.value.context["verification_error"]
        assert isinstance(error.value.__cause__, duckdb.ConnectionException)

    with patch.object(
        executor, "load_hmda_loans_partition", wraps=executor.load_hmda_loans_partition
    ) as load:
        retry = execute_approved_backfill(database, request)
    assert retry.mutation_state == "already_recovered"
    assert not any(call.kwargs.get("expected_identity") for call in load.call_args_list)


@pytest.mark.integration
@pytest.mark.parametrize(
    ("hour", "target_state"),
    [(7, "approved_before"), (8, "diverged"), (9, "expected_after")],
)
def test_profile_failure_distinguishes_equal_content_by_timestamp(
    tmp_path: Path,
    hour: int,
    target_state: str,
) -> None:
    source = _write_hmda_csv(tmp_path)
    candidate, proposal = _freshness_proposal_for_source(source, tmp_path)
    request = _freshness_request(_freshness_approval(proposal), proposal, candidate)
    database = tmp_path / "target.duckdb"
    with duckdb.connect(database) as connection:
        _load_stale_freshness_target(connection, source)
    observed = datetime(2026, 8, 15, hour, tzinfo=UTC)

    def fail_profile(connection: duckdb.DuckDBPyConnection, _: object) -> None:
        connection.execute("UPDATE raw.hmda_loans SET ingested_at = ?", [observed])
        raise ProfileSnapshotError("profile failed")

    with (
        patch.object(executor, "create_profile_snapshot", fail_profile),
        pytest.raises(BackfillValidationError) as error,
    ):
        execute_approved_backfill(database, request)

    with duckdb.connect(database, read_only=True) as reader:
        assert (
            partition_content_identity(reader, source_year=2025)
            == proposal.approved_before_identity
        )
        assert partition_max_ingested_at(reader, source_year=2025) == observed
    assert error.value.context["target_state"] == target_state
    assert error.value.context["actual_freshness_at"] == observed.isoformat()
    assert error.value.context["execution_mutation_state"] == "partition_changed"
    assert error.value.mutation_state == (
        "partition_changed" if hour == 9 else "diverged_after_profile_failure"
    )
    assert error.value.reconciliation_action == (
        "resume_verification" if hour == 9 else "request_new_validation_and_approval"
    )
    with patch.object(
        executor, "load_hmda_loans_partition", wraps=executor.load_hmda_loans_partition
    ) as load:
        if hour == 8:
            with pytest.raises(ApprovalGateError, match="compound state"):
                execute_approved_backfill(database, request)
        else:
            retry = execute_approved_backfill(database, request)
            assert retry.mutation_state == (
                "already_recovered" if hour == 9 else "partition_changed"
            )
    writes = [
        call for call in load.call_args_list if call.kwargs.get("expected_identity")
    ]
    assert len(writes) == (1 if hour == 7 else 0)
    with duckdb.connect(database, read_only=True) as reader:
        assert partition_max_ingested_at(reader, source_year=2025) == (
            observed if hour == 8 else datetime(2026, 8, 15, 9, tzinfo=UTC)
        )


@pytest.mark.integration
@pytest.mark.parametrize(
    ("commit", "cleanup", "unavailable"),
    [
        pytest.param(False, False, False, id="before-commit"),
        pytest.param(True, False, False, id="after-commit"),
        pytest.param(True, True, False, id="after-commit-cleanup-failed"),
        pytest.param(True, False, True, id="unknown"),
        pytest.param(True, True, True, id="unknown-cleanup-failed"),
    ],
)
def test_loader_failure_is_reconciled_with_persisted_partition(
    tmp_path: Path,
    commit: bool,
    cleanup: bool,
    unavailable: bool,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = _write_hmda_csv(tmp_path)
    candidate, proposal = _freshness_proposal_for_source(source, tmp_path)
    request = _freshness_request(_freshness_approval(proposal), proposal, candidate)
    database = tmp_path / "target.duckdb"
    with duckdb.connect(database) as connection:
        _load_stale_freshness_target(connection, source)

    if unavailable:

        def cannot_read(*args: object) -> None:
            raise duckdb.IOException("committed state unavailable")

        monkeypatch.setattr(executor, "committed_state_reader", cannot_read)
    load = executor.load_hmda_loans_partition

    def lose_response(connection: duckdb.DuckDBPyConnection, *args, **kwargs) -> int:
        if "expected_identity" not in kwargs:
            return load(connection, *args, **kwargs)
        if commit:
            load(connection, *args, **kwargs)
        connection.close()
        raise duckdb.IOException("loader disconnected")

    with (
        patch.object(
            executor,
            "TemporaryDirectory",
            _fail_cleanup if cleanup else TemporaryDirectory,
        ),
        patch.object(executor, "load_hmda_loans_partition", lose_response),
        pytest.raises(
            BackfillValidationError, match="승인된 backfill validation 실행에 실패"
        ) as error,
    ):
        execute_approved_backfill(database, request)

    with duckdb.connect(database, read_only=True) as reader:
        assert partition_max_ingested_at(reader, source_year=2025) == datetime(
            2026, 8, 15, 9 if commit else 7, tzinfo=UTC
        )
    if unavailable:
        assert error.value.context["target_state"] == "unavailable"
        assert error.value.mutation_state == "not_reported"
        assert (
            error.value.reconciliation_action == "request_new_validation_and_approval"
        )
    elif commit:
        assert error.value.context["target_state"] == "expected_after"
        assert error.value.mutation_state == "partition_changed"
        assert error.value.reconciliation_action == "resume_verification"
    else:
        assert error.value.context["target_state"] == "approved_before"
        assert error.value.mutation_state is None
        assert error.value.reconciliation_action is None
    assert isinstance(error.value.__cause__, duckdb.IOException)
    if cleanup:
        assert error.value.context["cleanup_error"] == "staging cleanup failed"
    retry = execute_approved_backfill(database, request)
    assert retry.mutation_state == (
        "already_recovered" if commit else "partition_changed"
    )


@pytest.mark.integration
def test_loader_failure_reads_selected_attached_database(tmp_path: Path) -> None:
    source = _write_hmda_csv(tmp_path)
    candidate, proposal = _freshness_proposal_for_source(source, tmp_path)
    request = _freshness_request(_freshness_approval(proposal), proposal, candidate)
    database = tmp_path / "target.duckdb"
    with duckdb.connect(database) as connection:
        _load_stale_freshness_target(connection, source)

    load = executor.load_hmda_loans_partition

    def fail_after_commit(
        connection: duckdb.DuckDBPyConnection, *args, **kwargs
    ) -> int:
        count = load(connection, *args, **kwargs)
        if "expected_identity" in kwargs:
            raise duckdb.IOException("lost response after commit")
        return count

    with database_mutation_lock(database), duckdb.connect() as connection:
        connection.execute(
            f"ATTACH {quote_string_literal(database.as_posix())} AS chosen"
        )
        connection.execute("USE chosen")
        with (
            patch.object(executor, "load_hmda_loans_partition", fail_after_commit),
            pytest.raises(BackfillValidationError) as error,
        ):
            execute_approved_backfill(connection, request)

    with duckdb.connect(database, read_only=True) as reader:
        assert partition_max_ingested_at(reader, source_year=2025) == datetime(
            2026, 8, 15, 9, tzinfo=UTC
        )
    assert error.value.context["target_state"] == "expected_after"
    assert error.value.mutation_state == "partition_changed"
    assert error.value.reconciliation_action == "resume_verification"
    assert (
        execute_approved_backfill(database, request).mutation_state
        == "already_recovered"
    )


@contextmanager
def _fail_cleanup() -> Generator[str]:
    try:
        with TemporaryDirectory() as directory:
            yield directory
    finally:
        raise OSError("staging cleanup failed")
