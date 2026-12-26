"""내용이 같아도 적재 시각에 따라 복구 여부를 판정하고 검증 근거를 보존한다."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

import duckdb
import pytest

import hmda_reliability.reliability.remediation.recovery.executor as recovery_executor
from hmda_reliability.data_platform.duckdb import DuckDBConnectionManager
from hmda_reliability.hmda_data import (
    partition_content_identity,
    partition_max_ingested_at,
)
from hmda_reliability.reliability import (
    ApprovalGateError,
    BackfillValidationError,
    execute_approved_backfill,
)
from tests.reliability.backfill_support import (
    _freshness_approval,
    _freshness_proposal_for_source,
    _freshness_request,
    _load_stale_freshness_target,
    _write_hmda_csv,
)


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
@pytest.mark.parametrize(
    ("candidate_at", "message"),
    [
        (datetime(2026, 8, 15, 8, 59, tzinfo=UTC), "candidate.*freshness"),
        (datetime(2026, 8, 15, 10, tzinfo=UTC), "freshness observation"),
    ],
)
def test_freshness_recovery_rejects_candidate_timestamp_mismatch(
    tmp_path: Path, candidate_at: datetime, message: str
) -> None:
    source_path = _write_hmda_csv(tmp_path)
    candidate_path, proposal = _freshness_proposal_for_source(source_path, tmp_path)
    approval = _freshness_approval(proposal)
    with DuckDBConnectionManager() as candidate:
        candidate.execute(
            """
            CREATE TABLE candidate AS
            SELECT * REPLACE (? AS ingested_at)
            FROM read_parquet(?)
            """,
            [candidate_at, candidate_path.as_posix()],
        )
        candidate_path.unlink()
        candidate.execute(
            "COPY candidate TO ? (FORMAT PARQUET)",
            [candidate_path.as_posix()],
        )

    with DuckDBConnectionManager() as connection:
        _load_stale_freshness_target(connection, source_path)
        before_freshness = partition_max_ingested_at(connection, source_year=2025)

        with pytest.raises(ApprovalGateError, match=message) as error:
            execute_approved_backfill(
                connection,
                _freshness_request(approval, proposal, candidate_path),
            )
        after_freshness = partition_max_ingested_at(connection, source_year=2025)

    assert error.value.reason == "invalid_candidate"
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

        with pytest.raises(ApprovalGateError, match="candidate freshness") as error:
            execute_approved_backfill(
                connection,
                _freshness_request(approval, proposal, candidate_path),
            )
        after_freshness = partition_max_ingested_at(connection, source_year=2025)

    assert error.value.reason == "invalid_candidate"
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

        with pytest.raises(ApprovalGateError, match="freshness|새 validation") as error:
            execute_approved_backfill(connection, expired_request)
        after_freshness = partition_max_ingested_at(connection, source_year=2025)

    # 같은 승인으로 재실행할 때도 대상 대조에 앞서 후보의 유효 기간을 검사한다.
    assert error.value.reason == "invalid_candidate"
    assert after_freshness == datetime(2026, 8, 15, 9, 0, tzinfo=UTC)


@pytest.mark.integration
@pytest.mark.parametrize(
    ("hour", "message"),
    [(8, "compound state.*새 validation과 approval"), (10, "freshness observation")],
)
def test_freshness_recovery_blocks_diverged_target_without_mutation(
    tmp_path: Path, hour: int, message: str
) -> None:
    source = _write_hmda_csv(tmp_path)
    candidate, proposal = _freshness_proposal_for_source(source, tmp_path)
    request = _freshness_request(_freshness_approval(proposal), proposal, candidate)
    with DuckDBConnectionManager() as connection:
        _load_stale_freshness_target(connection, source)
        connection.execute(
            "UPDATE raw.hmda_loans SET ingested_at = ?",
            [datetime(2026, 8, 15, hour, tzinfo=UTC)],
        )
        before = connection.execute("SELECT * FROM raw.hmda_loans").fetchall()
        with pytest.raises(ApprovalGateError, match=message) as error:
            execute_approved_backfill(connection, request)

        assert error.value.reason == "diverged_target"
        assert connection.execute("SELECT * FROM raw.hmda_loans").fetchall() == before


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
        with pytest.raises(
            ApprovalGateError, match="새 validation과 approval"
        ) as error:
            execute_approved_backfill(
                connection,
                _freshness_request(approval, proposal, candidate_path),
            )
        after_freshness = partition_max_ingested_at(connection, source_year=2025)

    assert error.value.reason == "stale_target"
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
