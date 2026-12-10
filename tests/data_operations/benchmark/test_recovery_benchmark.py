"""Opt-in timing of approved W0 content recovery on fresh DuckDB files."""

from contextlib import ExitStack
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from pytest_benchmark.fixture import BenchmarkFixture

from hmda_reliability.data_operations import DataOperationRequest
from hmda_reliability.data_platform.duckdb import DuckDBConnectionManager
from hmda_reliability.data_platform.sql import qualify_table_name
from hmda_reliability.hmda_data import (
    PartitionContentIdentity,
    partition_content_identity,
)
from hmda_reliability.reliability import (
    Approval,
    ApprovalStatus,
    ApprovedBackfillRequest,
    BackfillValidationResult,
    ProfileSnapshotRequest,
    RecoveryProposal,
    execute_approved_backfill,
)
from tests.data_operations.benchmark.rounds import record_workload
from tests.data_operations.benchmark.workload import (
    PreparedWorkload,
    build_synthetic_workload,
    run_raw_load,
    verify_loaded_bronze,
)

pytestmark = [pytest.mark.integration, pytest.mark.benchmark]

_OBSERVED_AT = datetime(2026, 1, 1, tzinfo=UTC)


def _load_verified(
    workload: PreparedWorkload, database_path: Path
) -> PartitionContentIdentity:
    request = DataOperationRequest(
        database_path=database_path,
        source_root=workload.source_root,
        source_year=workload.spec.source_year,
    )
    return verify_loaded_bronze(request, run_raw_load(request), workload.expected)


def _approved_request(
    clean: PreparedWorkload,
    before: PartitionContentIdentity,
    expected: PartitionContentIdentity,
) -> ApprovedBackfillRequest:
    # The executor receives synthetic approval evidence. dbt has its own benchmark.
    proposal = RecoveryProposal(
        proposal_id="w0-recovery-proposal",
        incident_id="w0-content-drift",
        incident_type="synthetic_content_drift",
        table_name=expected.table_name,
        source_year=expected.source_year,
        candidate_identity=expected,
        approved_before_identity=before,
        expected_after_identity=expected,
        validation_evidence_refs=(expected.digest,),
        dbt_projection_id="synthetic-w0-projection",
        target_actions=("overwrite_partition", "rerun_profile_snapshot"),
    )
    approval = Approval(
        approval_id="w0-recovery-approval",
        incident_id=proposal.incident_id,
        status=ApprovalStatus.APPROVED,
        requested_by="synthetic-operator",
        requested_at=_OBSERVED_AT,
        approved_by="synthetic-owner",
        approved_at=_OBSERVED_AT,
        requested_actions=proposal.target_actions,
        recovery_proposal=proposal,
    )
    return ApprovedBackfillRequest(
        approval=approval,
        proposal=proposal,
        source_paths=(clean.source_path,),
        source_year=expected.source_year,
        table_name=expected.table_name,
        profile_request=ProfileSnapshotRequest(
            asset_name=expected.table_name,
            table_name=expected.table_name,
            partition_column="source_year",
            partition=expected.source_year,
            profile_columns=("loan_amount", "income"),
            observed_at=_OBSERVED_AT,
        ),
    )


def _verify_recovery(
    database_path: Path,
    expected: PartitionContentIdentity,
    result: BackfillValidationResult,
) -> None:
    with DuckDBConnectionManager(database_path, read_only=True) as connection:
        actual = partition_content_identity(
            connection, source_year=expected.source_year, table_name=expected.table_name
        )
        table = qualify_table_name(expected.table_name)
        total_rows = connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()

    assert actual == expected
    assert total_rows == (expected.row_count,)
    assert result.mutation_state == "partition_changed"
    assert result.validation_passed
    assert result.actual_identity == expected
    assert result.row_count == expected.row_count
    assert result.executed_actions == ["overwrite_partition", "rerun_profile_snapshot"]


def test_benchmark_approved_backfill_w0(
    benchmark: BenchmarkFixture,
    w0_benchmark_workload: PreparedWorkload,
    tmp_path: Path,
) -> None:
    clean = w0_benchmark_workload
    dirty = build_synthetic_workload(
        replace(clean.spec, mutate_first_row=True), tmp_path / "dirty-source"
    )
    record_workload(benchmark, clean, "approved-backfill")

    with TemporaryDirectory(dir=tmp_path) as reference:
        expected = _load_verified(clean, Path(reference) / "reference.duckdb")
    benchmark.extra_info["expected_after_digest"] = expected.digest

    with ExitStack() as round_resources:
        database_path: Path
        request: ApprovedBackfillRequest
        result: BackfillValidationResult

        def setup() -> None:
            nonlocal database_path, request
            round_dir = round_resources.enter_context(TemporaryDirectory(dir=tmp_path))
            database_path = Path(round_dir) / "recovery.duckdb"
            before = _load_verified(dirty, database_path)
            assert before != expected
            benchmark.extra_info["approved_before_digest"] = before.digest
            request = _approved_request(clean, before, expected)

        def target() -> None:
            nonlocal result
            result = execute_approved_backfill(database_path, request)

        def teardown() -> None:
            try:
                _verify_recovery(database_path, expected, result)
            finally:
                round_resources.close()

        benchmark.pedantic(
            target, setup=setup, teardown=teardown, rounds=5, warmup_rounds=1
        )
        if benchmark.disabled:
            teardown()
