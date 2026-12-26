"""복구된 대상은 검증만 재개하고 상태가 달라지면 추가 변경을 막는다."""

from __future__ import annotations

from pathlib import Path
from typing import cast

import duckdb
import pytest

import hmda_reliability.reliability.remediation.recovery.executor as recovery_executor
from hmda_reliability.data_platform.duckdb import DuckDBConnectionManager
from hmda_reliability.hmda_data import (
    load_hmda_loans_partition,
    partition_content_identity,
)
from hmda_reliability.reliability import (
    ApprovalGateError,
    ApprovalStatus,
    BackfillValidationError,
    execute_approved_backfill,
)
from tests.reliability.backfill_support import (
    _approval,
    _proposal_for_source,
    _request,
    _write_hmda_csv,
)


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

        with pytest.raises(ApprovalGateError, match="diverged state") as error:
            execute_approved_backfill(
                connection,
                _request(
                    approval=approval,
                    proposal=proposal,
                    source_paths=(source_path,),
                ),
            )
        after = partition_content_identity(connection, source_year=2025)

    assert error.value.reason == "diverged_target"
    assert after == diverged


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
