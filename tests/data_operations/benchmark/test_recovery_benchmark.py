"""Opt-in timing of W0 recovery decisions on fresh DuckDB files."""

import fcntl
from collections.abc import Callable, Generator
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from dataclasses import replace
from datetime import UTC, datetime
from hashlib import sha256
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
    ApprovalGateError,
    ApprovalStatus,
    ApprovedBackfillRequest,
    BackfillValidationResult,
    ProfileSnapshotRequest,
    RecoveryProposal,
    execute_approved_backfill,
)
from tests.data_operations.benchmark.rounds import benchmark_rejection, record_workload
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


@pytest.fixture(scope="module")
def w0_dirty_workload(
    w0_benchmark_workload: PreparedWorkload, tmp_path_factory: pytest.TempPathFactory
) -> PreparedWorkload:
    return build_synthetic_workload(
        replace(w0_benchmark_workload.spec, mutate_first_row=True),
        tmp_path_factory.mktemp("w0_dirty_source"),
    )


def _record_recovery(
    benchmark: BenchmarkFixture,
    clean: PreparedWorkload,
    dirty: PreparedWorkload,
    scenario: str,
) -> None:
    record_workload(benchmark, clean, scenario)
    benchmark.extra_info["candidate_parquet_sha256"] = sha256(
        clean.source_path.read_bytes()
    ).hexdigest()
    benchmark.extra_info["initial_parquet_sha256"] = sha256(
        dirty.source_path.read_bytes()
    ).hexdigest()


def _load_verified(
    workload: PreparedWorkload, database_path: Path
) -> PartitionContentIdentity:
    request = DataOperationRequest(
        database_path=database_path,
        source_root=workload.source_root,
        source_year=workload.spec.source_year,
    )
    return verify_loaded_bronze(request, run_raw_load(request), workload.expected)


def _backfill_request(
    clean: PreparedWorkload,
    before: PartitionContentIdentity,
    expected: PartitionContentIdentity,
    *,
    rejected: bool = False,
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
        status=ApprovalStatus.REJECTED if rejected else ApprovalStatus.APPROVED,
        requested_by="synthetic-operator",
        requested_at=_OBSERVED_AT,
        approved_by=None if rejected else "synthetic-owner",
        approved_at=None if rejected else _OBSERVED_AT,
        rejected_by="synthetic-owner" if rejected else None,
        rejected_at=_OBSERVED_AT if rejected else None,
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
    request: ApprovedBackfillRequest,
    before: PartitionContentIdentity,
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
    assert result.approval_id == request.approval.approval_id
    assert (
        result.incident_id
        == request.approval.incident_id
        == request.proposal.incident_id
    )
    assert result.partition == str(request.source_year)
    assert (
        result.approved_before_identity
        == before
        == request.proposal.approved_before_identity
    )
    assert (
        result.expected_after_identity
        == expected
        == request.proposal.expected_after_identity
    )
    assert result.mutation_state == "partition_changed"
    assert result.reconciliation_action == "overwrite_partition"
    assert result.validation_passed
    assert result.actual_identity == expected
    assert result.row_count == expected.row_count
    assert result.executed_actions == ["overwrite_partition", "rerun_profile_snapshot"]

    profile = result.profile_snapshot
    assert profile.asset_name == request.profile_request.asset_name
    assert profile.partition == str(request.profile_request.partition)
    assert profile.observed_at == request.profile_request.observed_at
    assert profile.row_count == expected.row_count
    assert profile.null_rates == {"loan_amount": 0.0, "income": 0.0}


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
    w0_dirty_workload: PreparedWorkload,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    contended: bool,
) -> None:
    clean = w0_benchmark_workload
    dirty = w0_dirty_workload
    scenario = "approved-backfill-lock-wait" if contended else "approved-backfill"
    _record_recovery(benchmark, clean, dirty, scenario)
    waits: list[float] = []
    if contended:
        benchmark.extra_info["controlled_hold_seconds"] = _CONTROLLED_HOLD_SECONDS

    with TemporaryDirectory(dir=tmp_path) as reference:
        expected = _load_verified(clean, Path(reference) / "reference.duckdb")
    benchmark.extra_info["expected_after_digest"] = expected.digest

    with ExitStack() as round_resources:
        database_path: Path
        before: PartitionContentIdentity
        request: ApprovedBackfillRequest
        result: BackfillValidationResult
        waits_before_round: int

        def setup() -> None:
            nonlocal database_path, before, request, waits_before_round
            round_dir = round_resources.enter_context(TemporaryDirectory(dir=tmp_path))
            database_path = Path(round_dir) / "recovery.duckdb"
            before = _load_verified(dirty, database_path)
            assert before != expected
            recorded_before_digest = benchmark.extra_info.setdefault(
                "approved_before_digest", before.digest
            )
            assert recorded_before_digest == before.digest
            request = _backfill_request(clean, before, expected)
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
                _verify_recovery(database_path, request, before, expected, result)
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


def test_benchmark_rejected_backfill_w0(
    benchmark: BenchmarkFixture,
    w0_benchmark_workload: PreparedWorkload,
    w0_dirty_workload: PreparedWorkload,
    tmp_path: Path,
) -> None:
    clean, dirty = w0_benchmark_workload, w0_dirty_workload
    _record_recovery(benchmark, clean, dirty, "rejected-backfill")
    with TemporaryDirectory(dir=tmp_path) as reference:
        expected = _load_verified(clean, Path(reference) / "reference.duckdb")

    def prepare(
        path: Path,
    ) -> tuple[
        Callable[[], BackfillValidationResult], Callable[[ApprovalGateError], None]
    ]:
        load = DataOperationRequest(
            database_path=path,
            source_root=dirty.source_root,
            source_year=dirty.spec.source_year,
        )
        result = run_raw_load(load)
        before = verify_loaded_bronze(load, result, dirty.expected)
        assert before != expected
        request = _backfill_request(clean, before, expected, rejected=True)

        def verify(error: ApprovalGateError) -> None:
            assert (
                f"approval_id={request.approval.approval_id}, status=rejected"
                in str(error)
            )
            assert verify_loaded_bronze(load, result, dirty.expected) == before

        return lambda: execute_approved_backfill(path, request), verify

    benchmark_rejection(benchmark, tmp_path, ApprovalGateError, prepare)
