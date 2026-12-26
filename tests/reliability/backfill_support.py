"""Backfill 테스트에서 공유하는 합성 입력과 승인 요청을 만든다."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import duckdb

from hmda_reliability.data_platform.duckdb import DuckDBConnectionManager
from hmda_reliability.hmda_data import (
    HMDA_LOANS_TABLE,
    PartitionContentIdentity,
    load_hmda_loans_partition,
    partition_content_identity,
)
from hmda_reliability.reliability import (
    Approval,
    ApprovalStatus,
    ApprovedBackfillRequest,
    ProfileSnapshotRequest,
    RecoveryProposal,
)


def _request(
    *,
    approval: Approval,
    proposal: RecoveryProposal | None = None,
    source_paths: tuple[Path, ...],
    source_year: int = 2025,
    partition_column: str = "activity_year",
) -> ApprovedBackfillRequest:
    proposal = proposal or approval.recovery_proposal or _proposal()
    return ApprovedBackfillRequest(
        approval=approval,
        proposal=proposal,
        table_name=proposal.table_name,
        source_paths=source_paths,
        source_year=source_year,
        profile_request=ProfileSnapshotRequest(
            asset_name=proposal.table_name,
            table_name=proposal.table_name,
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


def _proposal_for_source(
    source_path: Path, *, table_name: str = HMDA_LOANS_TABLE
) -> RecoveryProposal:
    with DuckDBConnectionManager() as connection:
        load_hmda_loans_partition(
            connection, [source_path], 2025, table_name=table_name
        )
        expected = partition_content_identity(
            connection, source_year=2025, table_name=table_name
        )
    before = PartitionContentIdentity(
        table_name=table_name,
        source_year=2025,
        row_count=0,
        digest="sha256-v1:"
        + "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    )
    return RecoveryProposal(
        proposal_id="recovery_volume_drop_2025",
        incident_id="inc_volume_drop_2025",
        incident_type="volume_drop",
        table_name=table_name,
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
