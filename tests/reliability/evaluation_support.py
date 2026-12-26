"""평가별 승인 이후의 커밋 응답 유실과 재조회 결과를 대조한다."""

from collections.abc import Callable
from pathlib import Path

import duckdb
import pytest

from hmda_reliability.data_platform.duckdb import current_database_path
from hmda_reliability.reliability import (
    EvaluationCaseResult,
    build_evaluation_report,
    render_evaluation_report_markdown,
)


def approve_with_lost_commit_response[Proposal, Approval](
    approve: Callable[[Proposal], Approval],
    monkeypatch: pytest.MonkeyPatch,
    target: Path,
    *,
    reader_available: bool,
) -> Callable[[Proposal], Approval]:
    """초기 결함 주입과 후보 적재를 마치고 대상 교체를 커밋한 뒤 응답만 잃는다."""
    execute = duckdb.DuckDBPyConnection.execute
    cursor = duckdb.DuckDBPyConnection.cursor
    committed_writer: duckdb.DuckDBPyConnection | None = None

    def fail_reader(writer: duckdb.DuckDBPyConnection) -> duckdb.DuckDBPyConnection:
        if writer is committed_writer:
            raise duckdb.IOException("target unavailable")
        return cursor(writer)

    def lose_response(
        connection: duckdb.DuckDBPyConnection, query: str, parameters: object = None
    ) -> duckdb.DuckDBPyConnection:
        nonlocal committed_writer
        result = execute(connection, query, parameters)
        if query == "COMMIT" and current_database_path(connection) == target:
            committed_writer = connection
            if not reader_available:
                monkeypatch.setattr(duckdb.DuckDBPyConnection, "cursor", fail_reader)
            raise duckdb.IOException("lost commit response")
        return result

    def approve_and_arm(proposal: Proposal) -> Approval:
        approval = approve(proposal)
        monkeypatch.setattr(duckdb.DuckDBPyConnection, "execute", lose_response)
        return approval

    return approve_and_arm


def assert_commit_failure_report(
    case: EvaluationCaseResult,
    *,
    reader_available: bool,
    committed_stage: str = "after_partition_mutation",
    unknown_stage: str = "mutation_outcome_unknown",
) -> None:
    rendered = render_evaluation_report_markdown(build_evaluation_report([case]))
    assert case.case_name == "recovery_failure"
    assert not case.action_passed
    if reader_available:
        assert case.target_mutated is True
        assert case.failure_stage == committed_stage
        assert case.reconciliation_action == "resume_verification"
        assert f"| FAIL | YES | {committed_stage} | resume_verification |" in rendered
    else:
        assert case.target_mutated is None
        assert case.failure_stage == unknown_stage
        assert case.reconciliation_action == "request_new_validation_and_approval"
        assert (
            f"| FAIL | - | {unknown_stage} | request_new_validation_and_approval |"
        ) in rendered
        assert "target_state:unavailable" in rendered
        assert "state_error:target unavailable" in rendered
