"""원본을 읽기 전에 승인 여부와 요청 범위를 검사한다."""

from __future__ import annotations

from pathlib import Path
from typing import cast

import pytest
from pydantic import ValidationError

import hmda_reliability.reliability as reliability
from hmda_reliability.data_platform.duckdb import DuckDBConnectionManager
from hmda_reliability.hmda_data import HMDA_LOANS_TABLE
from hmda_reliability.reliability import (
    ApprovalGateError,
    ApprovalStatus,
    ApprovedBackfillRequest,
    ProfileSnapshotRequest,
    execute_approved_backfill,
)
from tests.reliability.backfill_support import _approval, _proposal, _request


@pytest.mark.unit
def test_approval_gate_reason_is_independent_of_exception_message() -> None:
    message = "candidate content"
    legacy = ApprovalGateError(message)
    assert legacy.reason is None

    reason = reliability.ApprovalGateReason.DIVERGED_TARGET
    error = ApprovalGateError(message, reason=reason)
    assert error.reason is reason
    assert error.args == legacy.args == (message,)
    assert str(error) == str(legacy) == message


@pytest.mark.component
def test_pending_approval_blocks_before_source_access(tmp_path: Path) -> None:
    """미승인 요청은 source 파일을 보기 전에 차단된다."""

    missing_source = tmp_path / "missing.csv"

    with (
        DuckDBConnectionManager() as connection,
        pytest.raises(ApprovalGateError, match="승인되지 않은 backfill") as error,
    ):
        execute_approved_backfill(
            connection,
            _request(
                approval=_approval(ApprovalStatus.PENDING),
                source_paths=(missing_source,),
            ),
        )

    assert error.value.reason == "incomplete_approval"


@pytest.mark.component
def test_approval_without_backfill_actions_is_rejected(tmp_path: Path) -> None:
    """다른 action 승인을 partition overwrite에 재사용하지 못하게 한다."""

    approval = _approval(ApprovalStatus.APPROVED).model_copy(
        update={"requested_actions": ["inspect_source"]}
    )

    with (
        DuckDBConnectionManager() as connection,
        pytest.raises(ApprovalGateError, match="action") as error,
    ):
        execute_approved_backfill(
            connection,
            _request(
                approval=approval,
                source_paths=(tmp_path / "missing.csv",),
            ),
        )

    assert error.value.reason == "incomplete_approval"


@pytest.mark.unit
def test_approved_action_set_is_immutable() -> None:
    """승인 이후 action scope를 nested mutation으로 바꿀 수 없다."""

    approval = _approval(ApprovalStatus.APPROVED)

    with pytest.raises(AttributeError):
        cast(list[str], approval.requested_actions).append("delete_partition")

    assert approval.requested_actions == (
        "overwrite_partition",
        "rerun_profile_snapshot",
    )


@pytest.mark.component
def test_approval_gate_revalidates_model_copy_updates(tmp_path: Path) -> None:
    """Pydantic copy로 validator를 우회한 approval은 실행 경계에서 거부한다."""

    proposal = _proposal()
    approval = _approval(ApprovalStatus.PENDING).model_copy(
        update={
            "status": ApprovalStatus.APPROVED,
            "requested_actions": [
                "overwrite_partition",
                "rerun_profile_snapshot",
            ],
            "recovery_proposal": proposal,
        }
    )
    request = _request(
        approval=_approval(ApprovalStatus.APPROVED, proposal=proposal),
        proposal=proposal,
        source_paths=(tmp_path / "missing.csv",),
    ).model_copy(update={"approval": approval})

    with (
        DuckDBConnectionManager() as connection,
        pytest.raises(ApprovalGateError, match="contract") as error,
    ):
        execute_approved_backfill(connection, request)

    assert error.value.reason == "incomplete_approval"
    assert isinstance(error.value.__cause__, ValidationError)


@pytest.mark.component
def test_mismatched_recovery_proposal_is_rejected_before_source_access(
    tmp_path: Path,
) -> None:
    """Approval과 request의 exact proposal이 다르면 source 접근 전에 차단한다."""

    approval = _approval(ApprovalStatus.APPROVED)
    mismatched = _proposal().model_copy(update={"dbt_projection_id": "dbt:other"})
    with (
        DuckDBConnectionManager() as connection,
        pytest.raises(ApprovalGateError, match="proposal") as error,
    ):
        execute_approved_backfill(
            connection,
            _request(
                approval=approval,
                proposal=mismatched,
                source_paths=(tmp_path / "missing.csv",),
            ),
        )

    assert error.value.reason == "incomplete_approval"


@pytest.mark.component
@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("table_name", "raw.other_loans"),
        ("source_year", 2024),
        ("source_file", "other.csv"),
    ],
)
def test_mismatched_request_scope_is_rejected_before_source_access(
    tmp_path: Path, field: str, value: str | int
) -> None:
    request = _request(
        approval=_approval(ApprovalStatus.APPROVED),
        source_paths=(tmp_path / "missing.csv",),
    )
    payload = request.model_dump()
    payload[field] = value
    if field == "table_name":
        payload["profile_request"]["table_name"] = value
    elif field == "source_year":
        payload["profile_request"]["partition"] = value
    mismatched = ApprovedBackfillRequest.model_validate(payload)

    with (
        DuckDBConnectionManager() as connection,
        pytest.raises(ApprovalGateError, match="target scope") as error,
    ):
        execute_approved_backfill(connection, mismatched)

    assert error.value.reason == "incomplete_approval"


@pytest.mark.unit
def test_backfill_request_rejects_non_path_source_items() -> None:
    """source_paths 원소 타입 오류를 Pydantic validation error로 반환한다."""

    with pytest.raises(ValidationError, match="source_paths"):
        ApprovedBackfillRequest.model_validate(
            {
                "approval": _approval(ApprovalStatus.PENDING),
                "source_paths": [object()],
                "source_year": 2025,
                "profile_request": ProfileSnapshotRequest(
                    asset_name=HMDA_LOANS_TABLE,
                    table_name=HMDA_LOANS_TABLE,
                    partition_column="activity_year",
                    partition=2025,
                ),
            }
        )
