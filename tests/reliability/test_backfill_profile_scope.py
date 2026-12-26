"""승인된 범위만 교체하고 해당 연도 전체를 프로파일링한다."""

from __future__ import annotations

from pathlib import Path

import pytest

from hmda_reliability.data_platform.duckdb import DuckDBConnectionManager
from hmda_reliability.hmda_data import (
    load_hmda_loans_partition,
    partition_content_identity,
)
from hmda_reliability.reliability import (
    ApprovalGateError,
    ApprovalStatus,
    BackfillValidationError,
    RecoveryProposal,
    execute_approved_backfill,
)
from tests.reliability.backfill_support import (
    _approval,
    _freshness_approval,
    _freshness_proposal_for_source,
    _freshness_request,
    _load_stale_freshness_target,
    _proposal,
    _proposal_for_source,
    _request,
    _write_hmda_csv,
)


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
    other_year = tmp_path / "year_2024.csv"
    other_year.write_text("\n".join(source_path.read_text().splitlines()[:2]))
    source_path.write_text(source_path.read_text().replace("2025,", "2024,"))
    proposal = _proposal_for_source(source_path)
    request = _request(
        approval=_approval(ApprovalStatus.APPROVED, proposal=proposal),
        proposal=proposal,
        source_paths=(source_path, other_year),
    )
    with DuckDBConnectionManager() as connection:
        load_hmda_loans_partition(connection, [other_year], 2024)
        preserved = partition_content_identity(connection, source_year=2024)
        result = execute_approved_backfill(connection, request)
        assert partition_content_identity(connection, source_year=2024) == preserved
        assert connection.execute(
            "SELECT source_year, activity_year FROM raw.hmda_loans ORDER BY source_year"
        ).fetchall() == [(2024, 2025), (2025, 2024), (2025, 2024)]

    assert result.validation_passed
    assert result.actual_identity == proposal.candidate_identity
    assert result.profile_snapshot.partition == "2025"
    assert result.profile_snapshot.row_count == 2


@pytest.mark.integration
@pytest.mark.parametrize("other_activity_year", [2025, 2024])
def test_file_backfill_keeps_year_profile_and_other_file_content(
    tmp_path: Path, other_activity_year: int
) -> None:
    source_path = _write_hmda_csv(tmp_path)
    sentinel_path = tmp_path / "sentinel_2025.csv"
    sentinel_path.write_text(
        "activity_year,loan_purpose,action_taken,loan_amount,income,state_code,county_code\n"
        f"{other_activity_year},1,1,700000,80,CA,06001\n"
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
    assert replay.mutation_state == "already_recovered"
    assert replay.profile_snapshot.row_count == 3
    assert replay.reconciliation_action == "resume_verification"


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

        with pytest.raises(ApprovalGateError, match="profile population") as error:
            execute_approved_backfill(connection, request)

        assert error.value.reason == "profile_population_mismatch"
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
