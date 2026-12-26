"""원본의 임시 복사본을 검증하고 승인된 내용만 대상에 반영한다."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import cast

import pytest

import hmda_reliability.reliability.remediation.recovery.executor as recovery_executor
from hmda_reliability.data_platform.duckdb import DuckDBConnectionManager
from hmda_reliability.hmda_data import (
    PartitionContentIdentity,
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
@pytest.mark.parametrize("table_name", ["raw.hmda-loans", 'raw-data.hmda"loans'])
def test_backfill_stages_and_replays_quoted_table(
    tmp_path: Path, table_name: str
) -> None:
    source = _write_hmda_csv(tmp_path)
    proposal = _proposal_for_source(source, table_name=table_name)
    request = _request(
        approval=_approval(ApprovalStatus.APPROVED, proposal=proposal),
        source_paths=(source,),
    )
    with DuckDBConnectionManager() as connection:
        result = execute_approved_backfill(connection, request)
        replay = execute_approved_backfill(connection, request)
        persisted = partition_content_identity(
            connection, table_name=table_name, source_year=2025
        )

    assert result.mutation_state == "partition_changed"
    assert result.validation_passed and replay.validation_passed
    assert result.actual_identity == persisted == proposal.candidate_identity
    assert result.profile_snapshot.asset_name == table_name
    assert replay.mutation_state == "already_recovered"
    assert replay.executed_actions == ["rerun_profile_snapshot"]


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
        with pytest.raises(ApprovalGateError, match="candidate content") as error:
            execute_approved_backfill(
                connection,
                _request(
                    approval=approval,
                    proposal=proposal,
                    source_paths=(mismatched_source,),
                ),
            )
        after = partition_content_identity(connection, source_year=2025)

    assert error.value.reason == "invalid_candidate"
    assert before == proposal.approved_before_identity
    assert after == before
