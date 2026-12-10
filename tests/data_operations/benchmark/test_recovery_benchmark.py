"""Opt-in timing of approved W0 content recovery on fresh DuckDB files."""

import fcntl
from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from time import perf_counter
from typing import TextIO

import pytest
from pytest_benchmark.fixture import BenchmarkFixture

from hmda_reliability.data_operations import DataOperationRequest
from hmda_reliability.data_platform.duckdb import (
    DuckDBConnectionManager,
    database_mutation_lock,
)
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
_WARMUP_ROUNDS = 1
_MEASURED_ROUNDS = 5
_CONTROLLED_HOLD_SECONDS = 0.050
_BARRIER_TIMEOUT_SECONDS = 5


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


@contextmanager
def _hold_lock_until_contention(
    database_path: Path, monkeypatch: pytest.MonkeyPatch, waits: list[float]
) -> Generator[None]:
    lock_path = database_path.with_name(f".{database_path.name}.mutation.lock")
    original_flock = fcntl.flock
    acquired, contended, cancel = Event(), Event(), Event()

    def hold() -> None:
        with database_mutation_lock(database_path):
            acquired.set()
            assert contended.wait(_BARRIER_TIMEOUT_SECONDS), "backfill missed lock"
            # Delay starts only after the OS rejects the contender's lock probe.
            cancel.wait(_CONTROLLED_HOLD_SECONDS)

    def observe_wait(file: TextIO, operation: int) -> None:
        if operation == fcntl.LOCK_EX and Path(file.name) == lock_path:
            try:
                original_flock(file, operation | fcntl.LOCK_NB)
            except BlockingIOError:
                started_at = perf_counter()
                contended.set()
                original_flock(file, operation)
                waits.append(perf_counter() - started_at)
            return
        original_flock(file, operation)

    with ThreadPoolExecutor(max_workers=1) as executor:
        holder = executor.submit(hold)
        try:
            assert acquired.wait(_BARRIER_TIMEOUT_SECONDS), "holder missed lock"
            with monkeypatch.context() as patch:
                patch.setattr(fcntl, "flock", observe_wait)
                yield
        finally:
            cancel.set()
            contended.set()
            holder.result()


@pytest.mark.parametrize("contended", [False, True], ids=["uncontended", "lock-wait"])
def test_benchmark_approved_backfill_w0(
    benchmark: BenchmarkFixture,
    w0_benchmark_workload: PreparedWorkload,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    contended: bool,
) -> None:
    clean = w0_benchmark_workload
    dirty = build_synthetic_workload(
        replace(clean.spec, mutate_first_row=True), tmp_path / "dirty-source"
    )
    scenario = "approved-backfill-lock-wait" if contended else "approved-backfill"
    record_workload(benchmark, clean, scenario)
    waits: list[float] = []
    if contended:
        benchmark.extra_info["controlled_hold_seconds"] = _CONTROLLED_HOLD_SECONDS

    with TemporaryDirectory(dir=tmp_path) as reference:
        expected = _load_verified(clean, Path(reference) / "reference.duckdb")
    benchmark.extra_info["expected_after_digest"] = expected.digest

    with ExitStack() as round_resources:
        database_path: Path
        request: ApprovedBackfillRequest
        result: BackfillValidationResult
        waits_before_round: int

        def setup() -> None:
            nonlocal database_path, request, waits_before_round
            round_dir = round_resources.enter_context(TemporaryDirectory(dir=tmp_path))
            database_path = Path(round_dir) / "recovery.duckdb"
            before = _load_verified(dirty, database_path)
            assert before != expected
            recorded_before_digest = benchmark.extra_info.setdefault(
                "approved_before_digest", before.digest
            )
            assert recorded_before_digest == before.digest
            request = _approved_request(clean, before, expected)
            waits_before_round = len(waits)
            if contended:
                round_resources.enter_context(
                    _hold_lock_until_contention(database_path, monkeypatch, waits)
                )

        def target() -> None:
            nonlocal result
            result = execute_approved_backfill(database_path, request)

        def teardown() -> None:
            try:
                if contended:
                    assert len(waits) == waits_before_round + 1
                _verify_recovery(database_path, expected, result)
            finally:
                round_resources.close()

        benchmark.pedantic(
            target,
            setup=setup,
            teardown=teardown,
            rounds=_MEASURED_ROUNDS,
            warmup_rounds=_WARMUP_ROUNDS,
        )
        if benchmark.disabled:
            teardown()
        elif contended:
            benchmark.extra_info["observed_lock_wait_seconds_by_round"] = waits[
                _WARMUP_ROUNDS : _WARMUP_ROUNDS + _MEASURED_ROUNDS
            ]
