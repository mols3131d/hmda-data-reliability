"""행 수 감소 평가와 복구 검증 테스트."""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Callable
from contextlib import AbstractContextManager, ExitStack
from datetime import UTC, datetime
from pathlib import Path
from subprocess import CompletedProcess
from typing import cast

import duckdb
import pytest

import hmda_reliability.incident_evaluation.volume_drop as volume_drop
import hmda_reliability.reliability.remediation.recovery.executor as recovery_executor
from hmda_reliability import data_operations
from hmda_reliability.data_operations import (
    DataOperationRequest,
    DbtBuildResult,
    LifecycleResult,
    promote_dbt_artifacts,
    run_dbt_build,
    run_incident_lifecycle,
)
from hmda_reliability.data_operations.errors import DataOperationError
from hmda_reliability.data_platform.artifacts import (
    ArtifactProjectionLockError,
    artifact_projection_id,
    artifact_projection_lock,
)
from hmda_reliability.data_platform.duckdb import DuckDBConnectionManager
from hmda_reliability.hmda_data import (
    load_hmda_loans_partition,
    partition_content_identity,
)
from hmda_reliability.hmda_data.errors import HMDAStalePartitionError
from hmda_reliability.incident_evaluation import _recovery_failure
from hmda_reliability.reliability import (
    Approval,
    ApprovalGateError,
    ApprovalStatus,
    ApprovedBackfillRequest,
    BackfillValidationResult,
    ProfileSnapshot,
    RecoveryProposal,
    build_recovery_evaluation_case,
    create_profile_snapshot,
    evaluate_volume_drop_vertical_slice,
    execute_approved_backfill,
)
from hmda_reliability.reliability.assessment.profiling import ProfileSnapshotRequest
from hmda_reliability.reliability.errors import ProfileSnapshotError
from tests.reliability.evaluation_support import (
    approve_with_lost_commit_response,
    assert_commit_failure_report,
)


@pytest.mark.integration
def test_volume_drop_vertical_slice_is_deterministic_and_replay_safe(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Clean/volume-drop flow는 content recovery와 replay evidence를 재현한다."""

    source_path, request, validate_candidate = _volume_drop_dbt_fixture(
        tmp_path, monkeypatch
    )
    initial_projection_id = artifact_projection_id(
        request.dbt_manifest_path,
        request.dbt_run_results_path,
    )

    def validate_target(target_request: DataOperationRequest) -> str:
        result = run_dbt_build(target_request)
        promote_dbt_artifacts(result, target_request)
        return artifact_projection_id(
            target_request.dbt_manifest_path,
            target_request.dbt_run_results_path,
        )

    first = evaluate_volume_drop_vertical_slice(
        request=request,
        source_paths=(source_path,),
        workspace=tmp_path / "run-1",
        approve=_approved,
        validate_candidate=validate_candidate,
        validate_target=validate_target,
        sample_fraction=0.1,
    )
    second = evaluate_volume_drop_vertical_slice(
        request=request.model_copy(
            update={"database_path": tmp_path / "target-2.duckdb"}
        ),
        source_paths=(source_path,),
        workspace=tmp_path / "run-2",
        approve=_approved,
        validate_candidate=validate_candidate,
        validate_target=validate_target,
        sample_fraction=0.1,
    )

    assert first.fixture_identity == second.fixture_identity
    assert first.expected_recovery_identity == second.expected_recovery_identity
    assert first.clean_case.detected_incident_types == []
    assert first.volume_drop_case.detected_incident_types == ["volume_drop"]
    assert first.post_recovery_case.detected_incident_types == []
    assert first.recovery is not None
    assert first.replay is not None
    assert first.recovery.validation_passed
    assert first.replay.reconciliation_action == "resume_verification"
    assert first.candidate_dbt_projection_id != initial_projection_id
    assert first.target_dbt_projection_id is not None
    assert first.candidate_dbt_projection_id == second.candidate_dbt_projection_id
    assert first.target_dbt_projection_id == second.target_dbt_projection_id
    assert (
        artifact_projection_id(
            request.dbt_manifest_path,
            request.dbt_run_results_path,
        )
        == second.target_dbt_projection_id
    )


@pytest.mark.integration
def test_volume_drop_candidate_failure_stops_before_approval(tmp_path: Path) -> None:
    source_path, request = _volume_drop_fixture(tmp_path / "fixture")
    prior_projection_id = artifact_projection_id(
        request.dbt_manifest_path, request.dbt_run_results_path
    )

    def fail_candidate(_request: DataOperationRequest) -> str:
        raise DataOperationError(
            "candidate dbt failed",
            context={
                "run_target_path": str(tmp_path / "candidate-failed-run"),
                "return_code": 1,
            },
        )

    failed_candidate = evaluate_volume_drop_vertical_slice(
        request=request,
        source_paths=(source_path,),
        workspace=tmp_path / "run",
        approve=lambda _: pytest.fail("unexpected approval"),
        validate_candidate=fail_candidate,
        validate_target=lambda _: pytest.fail("unexpected target validation"),
        sample_fraction=0.1,
    )

    assert failed_candidate.recovery is None
    assert failed_candidate.post_recovery_case.failure_stage == (
        "before_target_mutation"
    )
    assert failed_candidate.post_recovery_case.artifact_projection_ids == [
        prior_projection_id
    ]
    assert (
        f"failed-run:{tmp_path / 'candidate-failed-run'}"
        in failed_candidate.post_recovery_case.evidence_refs
    )


@pytest.mark.integration
def test_volume_drop_propagates_runtime_error_after_promotion(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    source_path, request, validate_candidate = _volume_drop_dbt_fixture(
        tmp_path, monkeypatch
    )
    prior_projection_id = artifact_projection_id(
        request.dbt_manifest_path,
        request.dbt_run_results_path,
    )

    def fail_after_promotion(target_request: DataOperationRequest) -> str:
        result = run_dbt_build(target_request)
        result.manifest_path.write_text(
            '{"metadata":{"run":"post-promotion"}}',
            encoding="utf-8",
        )
        result.run_results_path.write_text(
            '{"metadata":{"run":"post-promotion"}}',
            encoding="utf-8",
        )
        result = result.model_copy(
            update={
                "projection_id": artifact_projection_id(
                    result.manifest_path,
                    result.run_results_path,
                )
            }
        )
        promote_dbt_artifacts(result, target_request)
        raise RuntimeError("post-promotion read failed")

    with pytest.raises(RuntimeError, match="post-promotion"):
        evaluate_volume_drop_vertical_slice(
            request=request,
            source_paths=(source_path,),
            workspace=tmp_path / "run",
            approve=_approved,
            validate_candidate=validate_candidate,
            validate_target=fail_after_promotion,
            sample_fraction=0.1,
        )

    assert (
        artifact_projection_id(
            request.dbt_manifest_path,
            request.dbt_run_results_path,
        )
        != prior_projection_id
    )


@pytest.mark.component
@pytest.mark.parametrize("name", ["clean.duckdb", "candidate.duckdb"])
@pytest.mark.parametrize("alias", ["direct", "symlink", "hardlink"])
def test_volume_drop_rejects_working_database_alias_before_writes(
    tmp_path: Path, name: str, alias: str
) -> None:
    source, request = _volume_drop_fixture(tmp_path / "fixture")
    workspace = tmp_path / "run"
    working_db = workspace / name
    if alias == "direct":
        request = request.model_copy(update={"database_path": working_db})
    elif alias == "symlink":
        request.database_path.symlink_to(working_db)
    else:
        workspace.mkdir()
        with duckdb.connect(request.database_path) as connection:
            connection.execute("CREATE TABLE sentinel AS SELECT 42 AS value")
        working_db.hardlink_to(request.database_path)
        original = working_db.read_bytes()

    _assert_alias_rejected(source, request, workspace)

    if alias == "hardlink":
        assert list(workspace.iterdir()) == [working_db]
        assert working_db.samefile(request.database_path)
        assert working_db.read_bytes() == original
    else:
        assert not workspace.exists()
        assert not request.database_path.exists()
        assert request.database_path.is_symlink() == (alias == "symlink")


def _assert_alias_rejected(
    source: Path, request: DataOperationRequest, workspace: Path
) -> None:
    with pytest.raises(ValueError, match="서로 달라야"):
        evaluate_volume_drop_vertical_slice(
            request=request,
            source_paths=(source,),
            workspace=workspace,
            approve=lambda _: pytest.fail("충돌 후 승인 요청"),
            validate_candidate=lambda _: pytest.fail("충돌 후 후보 검증"),
            validate_target=lambda _: pytest.fail("충돌 후 대상 검증"),
        )


@pytest.mark.component
@pytest.mark.parametrize(
    "alias",
    ["target", "workspace", "suffix", "file", "duckdb", "duckdb-file", "duckdb-home"],
)
def test_volume_drop_rejects_duckdb_path_aliases(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, alias: str
) -> None:
    monkeypatch.chdir(tmp_path)
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    source, request = _volume_drop_fixture(tmp_path / "fixture")
    physical = (tmp_path / "homedata" if alias == "suffix" else home) / "run"
    physical.mkdir(parents=True)
    db = physical / "candidate.duckdb"
    with duckdb.connect(db) as writer:
        writer.execute("CREATE TABLE sentinel AS SELECT 42 AS value")
    original = db.read_bytes()
    other = {
        "target": Path("~/run"),
        "workspace": Path("~/run"),
        "suffix": Path("~data/run"),
        "file": Path(f"file:{physical}"),
        "duckdb": Path(f"duckdb:{physical}"),
        "duckdb-file": Path(f"DuckDB:file:{physical}"),
        "duckdb-home": Path("duckdb:~/run"),
    }[alias]
    with duckdb.connect(other / db.name, read_only=True) as reader:
        assert reader.execute("SELECT value FROM sentinel").fetchone() == (42,)
    workspace, target = (
        (other, db) if alias == "workspace" else (physical, other / db.name)
    )
    _assert_alias_rejected(
        source, request.model_copy(update={"database_path": target}), workspace
    )
    assert list(physical.iterdir()) == [db]
    assert db.read_bytes() == original
    assert not other.exists()


@pytest.mark.integration
@pytest.mark.parametrize(
    ("target", "actual", "run"),
    [
        ("~/clean.duckdb", "home/clean.duckdb", "~"),
        ("duckdb:duckdb:clean.duckdb", "duckdb:clean.duckdb", "."),
    ],
)
def test_volume_drop_distinguishes_literal_path_components(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, target: str, actual: str, run: str
) -> None:
    monkeypatch.chdir(tmp_path)
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    source, request = _volume_drop_fixture(tmp_path / "fixture")
    workspace = tmp_path / run
    result = evaluate_volume_drop_vertical_slice(
        request=request.model_copy(update={"database_path": Path(target)}),
        source_paths=(source,),
        workspace=workspace,
        approve=_approved,
        validate_candidate=lambda _: "sha256:candidate",
        validate_target=lambda _: "sha256:target",
    )

    assert result.recovery is not None
    assert result.recovery.mutation_state == "partition_changed"
    assert not (tmp_path / actual).samefile(workspace / "clean.duckdb")


@pytest.mark.integration
def test_volume_drop_reuses_target_and_workspace_databases(tmp_path: Path) -> None:
    source_path, request = _volume_drop_fixture(tmp_path / "fixture")

    def evaluate() -> volume_drop.VolumeDropVerticalSliceResult:
        return evaluate_volume_drop_vertical_slice(
            request=request,
            source_paths=(source_path,),
            workspace=tmp_path / "run",
            approve=_approved,
            validate_candidate=lambda _: "sha256:candidate",
            validate_target=lambda _: "sha256:target",
        )

    first = evaluate()
    second = evaluate()

    assert first.recovery is not None and second.recovery is not None
    assert first.recovery.actual_identity == first.fixture_identity
    assert second.recovery.actual_identity == first.fixture_identity
    assert second.volume_drop_case.detected_incident_types == ["volume_drop"]
    assert second.replay is not None
    assert second.replay.mutation_state == "already_recovered"


@pytest.mark.integration
def test_volume_drop_vertical_slice_returns_pre_mutation_safety_cases(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Recovery gate failure를 evaluation evidence로 반환한다."""

    def evaluate(
        request: DataOperationRequest,
        source_path: Path,
        approve: Callable[[RecoveryProposal], Approval],
    ) -> volume_drop.VolumeDropVerticalSliceResult:
        return evaluate_volume_drop_vertical_slice(
            request=request,
            source_paths=(source_path,),
            workspace=request.database_path.with_suffix(""),
            approve=approve,
            validate_candidate=lambda _request: "sha256:candidate",
            validate_target=lambda _request: "sha256:target",
            sample_fraction=0.1,
        )

    invalid_source, invalid_request = _volume_drop_fixture(tmp_path / "invalid")

    def approve_then_invalidate(proposal: RecoveryProposal) -> Approval:
        invalid_source.write_text(
            invalid_source.read_text(encoding="utf-8").replace(",100,CA", ",101,CA"),
            encoding="utf-8",
        )
        return _approved(proposal)

    invalid_candidate = evaluate(
        invalid_request,
        invalid_source,
        approve_then_invalidate,
    )

    incomplete_source, incomplete_request = _volume_drop_fixture(
        tmp_path / "incomplete"
    )

    def approve_incomplete(proposal: RecoveryProposal) -> Approval:
        return _approved(proposal).model_copy(
            update={"requested_actions": ("overwrite_partition",)}
        )

    incomplete_approval = evaluate(
        incomplete_request,
        incomplete_source,
        approve_incomplete,
    )

    diverged_source, diverged_request = _volume_drop_fixture(tmp_path / "diverged")

    def approve_then_diverge(proposal: RecoveryProposal) -> Approval:
        with DuckDBConnectionManager(diverged_request.database_path) as connection:
            connection.execute("UPDATE raw.hmda_loans SET income = income + 1")
        return _approved(proposal)

    diverged_target = evaluate(
        diverged_request,
        diverged_source,
        approve_then_diverge,
    )

    stale_source, stale_request = _volume_drop_fixture(tmp_path / "stale")
    original_load = cast(Callable[..., int], load_hmda_loans_partition)
    load_count = 0

    def raise_stale_on_target_load(*args: object, **kwargs: object) -> int:
        nonlocal load_count
        load_count += 1
        if load_count == 2:
            raise HMDAStalePartitionError("stale")
        return original_load(*args, **kwargs)

    monkeypatch.setattr(
        recovery_executor,
        "load_hmda_loans_partition",
        raise_stale_on_target_load,
    )
    stale_target = evaluate(stale_request, stale_source, _approved)

    for result, case_name in (
        (invalid_candidate, "invalid_candidate"),
        (incomplete_approval, "incomplete_approval"),
        (diverged_target, "diverged_target"),
        (stale_target, "stale_target"),
    ):
        assert result.recovery is None
        assert result.replay is None
        assert result.post_recovery_case.case_name == case_name
        assert result.post_recovery_case.failure_stage == "before_target_mutation"
        assert not result.post_recovery_case.target_mutated
        assert result.post_recovery_case.artifact_projection_ids

    assert diverged_target.post_recovery_case.reconciliation_action == (
        "request_new_validation_and_approval"
    )
    assert stale_target.post_recovery_case.reconciliation_action == (
        "request_new_validation_and_approval"
    )


@pytest.mark.integration
@pytest.mark.parametrize("reader_available", [False, True])
def test_volume_drop_reports_lost_commit_response(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    reader_available: bool,
) -> None:
    source_path, request = _volume_drop_fixture(tmp_path / "fixture")
    result = evaluate_volume_drop_vertical_slice(
        request=request,
        source_paths=(source_path,),
        workspace=tmp_path / "run",
        approve=approve_with_lost_commit_response(
            _approved,
            monkeypatch,
            request.database_path,
            reader_available=reader_available,
        ),
        validate_candidate=lambda candidate: "sha256:candidate",
        validate_target=lambda _: pytest.fail("커밋 오류 후 검증을 진행했습니다."),
    )

    with duckdb.connect(request.database_path, read_only=True) as reader:
        assert partition_content_identity(reader, source_year=request.source_year) == (
            result.expected_recovery_identity
        )
    assert_commit_failure_report(
        result.post_recovery_case, reader_available=reader_available
    )


@pytest.mark.integration
def test_replay_profile_failure_preserves_completed_recovery_evidence(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """첫 recovery 뒤 replay failure는 이미 완료된 mutation을 숨기지 않는다."""

    source_path, request = _volume_drop_fixture(tmp_path / "fixture")
    snapshot_count = 0

    def fail_replay_snapshot(
        connection: duckdb.DuckDBPyConnection,
        profile_request: ProfileSnapshotRequest,
    ) -> ProfileSnapshot:
        nonlocal snapshot_count
        snapshot_count += 1
        if snapshot_count == 2:
            raise ProfileSnapshotError("replay profile failed")
        return create_profile_snapshot(connection, profile_request)

    monkeypatch.setattr(
        recovery_executor,
        "create_profile_snapshot",
        fail_replay_snapshot,
    )

    result = evaluate_volume_drop_vertical_slice(
        request=request,
        source_paths=(source_path,),
        workspace=tmp_path / "run",
        approve=_approved,
        validate_candidate=lambda _request: "sha256:candidate",
        validate_target=lambda _request: "sha256:target",
        sample_fraction=0.1,
    )

    assert result.recovery is not None
    assert result.recovery.mutation_state == "partition_changed"
    assert result.replay is None
    assert result.post_recovery_case.failure_stage == "after_partition_mutation"
    assert result.post_recovery_case.target_mutated
    assert result.post_recovery_case.reconciliation_action == "resume_verification"


@pytest.mark.integration
@pytest.mark.parametrize("wording", [None, "candidate content"])
def test_replay_diverged_target_requests_new_validation_and_approval(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    wording: str | None,
) -> None:
    """첫 recovery 뒤 diverged replay는 새 validation과 approval을 요구한다."""

    if wording is not None:
        monkeypatch.setattr(ApprovalGateError, "__str__", lambda _: wording)
    source_path, request = _volume_drop_fixture(tmp_path / "fixture")
    recovery_count = 0

    def diverge_after_first_recovery(
        target: Path, recovery_request: ApprovedBackfillRequest
    ) -> BackfillValidationResult:
        nonlocal recovery_count
        recovery_count += 1
        recovery = execute_approved_backfill(target, recovery_request)
        if recovery_count == 1:
            with DuckDBConnectionManager(target) as conn:
                conn.execute("UPDATE raw.hmda_loans SET income = income + 1")
        return recovery

    monkeypatch.setattr(
        volume_drop,
        "execute_approved_backfill",
        diverge_after_first_recovery,
    )

    result = evaluate_volume_drop_vertical_slice(
        request=request,
        source_paths=(source_path,),
        workspace=tmp_path / "run",
        approve=_approved,
        validate_candidate=lambda _request: "sha256:candidate",
        validate_target=lambda _request: "sha256:target",
        sample_fraction=0.1,
    )

    assert result.recovery is not None
    assert result.recovery.mutation_state == "partition_changed"
    assert result.replay is None
    assert result.post_recovery_case.failure_stage == "after_partition_mutation"
    assert result.post_recovery_case.target_mutated
    assert result.post_recovery_case.reconciliation_action == (
        "request_new_validation_and_approval"
    )
    if wording is not None:
        assert wording in result.post_recovery_case.evidence_refs


@pytest.mark.integration
def test_volume_drop_vertical_slice_preserves_source_file_scope(
    tmp_path: Path,
) -> None:
    """File-scoped recovery는 다른 source file을 synthetic input에 섞지 않는다."""

    selected = tmp_path / "selected_2025.csv"
    other = tmp_path / "other_2025.txt"
    header = (
        "activity_year,loan_purpose,action_taken,loan_amount,income,"
        "state_code,county_code"
    )
    selected.write_text(
        "\n".join([header, *[f"2025,1,1,{index},100,CA,06001" for index in range(10)]]),
        encoding="utf-8",
    )
    other.write_text(
        "not,a,valid,hmda,source",
        encoding="utf-8",
    )
    target = tmp_path / "dbt" / "target"
    target.mkdir(parents=True)
    (target / "manifest.json").write_text('{"sources":{},"nodes":{}}', encoding="utf-8")
    (target / "run_results.json").write_text("{}", encoding="utf-8")
    request = DataOperationRequest(
        database_path=tmp_path / "target.duckdb",
        source_root=tmp_path,
        source_file=selected.name,
        dbt_manifest_path=target / "manifest.json",
        dbt_run_results_path=target / "run_results.json",
        observed_at=datetime(2026, 6, 10, 0, 0, tzinfo=UTC),
    )

    def approve(proposal: RecoveryProposal) -> Approval:
        assert request.observed_at is not None
        return Approval(
            approval_id="approval_scoped",
            incident_id=proposal.incident_id,
            status=ApprovalStatus.APPROVED,
            requested_by="data-platform",
            requested_at=request.observed_at,
            approved_by="data-owner",
            approved_at=request.observed_at,
            requested_actions=proposal.target_actions,
            recovery_proposal=proposal,
        )

    result = evaluate_volume_drop_vertical_slice(
        request=request,
        source_paths=(selected, other),
        workspace=tmp_path / "run",
        approve=approve,
        validate_candidate=lambda _request: "sha256:candidate",
        validate_target=lambda _request: "sha256:target",
        sample_fraction=0.2,
    )

    assert result.fixture_identity.row_count == 10
    assert result.expected_recovery_identity.row_count == 10
    assert result.recovery is not None
    assert result.recovery.validation_passed
    failed_recovery = result.recovery.model_copy(update={"validation_passed": False})
    failed_case = build_recovery_evaluation_case(
        case_name="failed_content_validation",
        expected_incident_types=["volume_drop"],
        detected_incident_types=["volume_drop"],
        recovery=failed_recovery,
    )
    assert not failed_case.action_passed


@pytest.mark.integration
@pytest.mark.parametrize(
    "error", [DataOperationError, ProfileSnapshotError, ArtifactProjectionLockError]
)
def test_volume_drop_preserves_recovery_on_lifecycle_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: type[Exception]
) -> None:
    source, request = _volume_drop_fixture(tmp_path / "fixture")

    def fail_lifecycle(
        _request: DataOperationRequest, _baseline: ProfileSnapshot
    ) -> None:
        raise error("post-recovery lifecycle failed")

    def approve(proposal: RecoveryProposal) -> Approval:
        monkeypatch.setattr(data_operations, "run_incident_lifecycle", fail_lifecycle)
        return _approved(proposal)

    result = evaluate_volume_drop_vertical_slice(
        request=request,
        source_paths=(source,),
        workspace=tmp_path / "run",
        approve=approve,
        validate_candidate=lambda _: "sha256:candidate",
        validate_target=lambda _: pytest.fail("생애주기 실패 뒤 대상 검증"),
    )

    _assert_committed_recovery(request, result)
    case = result.post_recovery_case
    assert case.case_name == "post_recovery_lifecycle_failure"
    assert f"failure:{error.__name__}" in case.evidence_refs
    assert "post-recovery lifecycle failed" in case.evidence_refs
    assert case.artifact_projection_ids == [
        artifact_projection_id(request.dbt_manifest_path, request.dbt_run_results_path)
    ]
    assert result.target_dbt_failure is None
    assert result.target_dbt_failure_context is None


@pytest.mark.integration
@pytest.mark.parametrize("error", [duckdb.ConnectionException, duckdb.IOException])
def test_volume_drop_preserves_recovery_on_read_only_connection_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    error: type[duckdb.Error],
) -> None:
    source, request = _volume_drop_fixture(tmp_path / "fixture")

    def run_with_external_writer(
        target: DataOperationRequest, baseline: ProfileSnapshot
    ) -> LifecycleResult:
        # 잠금 획득 신호를 기다리고 생애주기 호출이 끝날 때 표준 입력을 닫는다.
        writer = (
            "import duckdb, sys\n"
            "with duckdb.connect(sys.argv[1]):\n"
            "    print('locked', flush=True)\n"
            "    sys.stdin.read()\n"
        )
        with subprocess.Popen(
            [sys.executable, "-c", writer, str(target.database_path)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        ) as process:
            assert process.stdout is not None
            assert process.stdout.readline().strip() == "locked"
            return run_incident_lifecycle(target, baseline)

    with ExitStack() as connections:

        def approve(proposal: RecoveryProposal) -> Approval:
            if error is duckdb.ConnectionException:
                connections.enter_context(duckdb.connect(request.database_path))
            else:
                monkeypatch.setattr(
                    data_operations, "run_incident_lifecycle", run_with_external_writer
                )
            return _approved(proposal)

        result = evaluate_volume_drop_vertical_slice(
            request=request,
            source_paths=(source,),
            workspace=tmp_path / "run",
            approve=approve,
            validate_candidate=lambda _: "sha256:candidate",
            validate_target=lambda _: pytest.fail("연결 실패 뒤 대상 검증"),
        )

    _assert_committed_recovery(request, result)
    case = result.post_recovery_case
    assert case.case_name == "post_recovery_lifecycle_failure"
    assert f"failure:{error.__name__}" in case.evidence_refs
    assert case.artifact_projection_ids == [
        artifact_projection_id(request.dbt_manifest_path, request.dbt_run_results_path)
    ]


@pytest.mark.integration
def test_volume_drop_preserves_target_and_observation_failures(tmp_path: Path) -> None:
    source, request = _volume_drop_fixture(tmp_path / "fixture")

    def fail_validation(target: DataOperationRequest) -> str:
        target.dbt_manifest_path.unlink()
        raise ValueError("invalid target result")

    result = evaluate_volume_drop_vertical_slice(
        request=request,
        source_paths=(source,),
        workspace=tmp_path / "run",
        approve=_approved,
        validate_candidate=lambda _: "sha256:candidate",
        validate_target=fail_validation,
    )

    _assert_committed_recovery(request, result)
    case = result.post_recovery_case
    assert case.case_name == "recovery_dbt_failure"
    assert case.expected_incident_types == case.detected_incident_types == []
    assert result.target_dbt_failure == "invalid target result"
    assert result.target_dbt_failure_context is None
    assert "failure:ValueError" in case.evidence_refs
    assert "invalid target result" in case.evidence_refs
    assert case.artifact_projection_ids == []
    assert "failure:ArtifactProjectionReadError" in case.evidence_refs
    assert f"artifact:{request.dbt_manifest_path}" in case.evidence_refs


def _assert_committed_recovery(
    request: DataOperationRequest, result: volume_drop.VolumeDropVerticalSliceResult
) -> None:
    assert result.recovery is not None
    assert result.recovery.mutation_state == "partition_changed"
    assert result.replay is not None
    assert result.replay.mutation_state == "already_recovered"
    assert result.recovery.actual_identity == result.fixture_identity
    assert result.replay.actual_identity == result.fixture_identity
    with duckdb.connect(request.database_path, read_only=True) as reader:
        assert partition_content_identity(reader, source_year=request.source_year) == (
            result.fixture_identity
        )
    assert result.candidate_dbt_projection_id == "sha256:candidate"
    assert result.target_dbt_projection_id is None
    case = result.post_recovery_case
    assert not case.action_passed
    assert case.failure_stage == "after_partition_mutation"
    assert case.target_mutated is True
    assert case.reconciliation_action == "resume_verification"


@pytest.mark.integration
def test_volume_drop_vertical_slice_records_target_dbt_failure(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Partition mutation 뒤 target dbt failure는 safety case evidence로 반환한다."""

    source_path = tmp_path / "year_2025.csv"
    source_path.write_text(
        "\n".join(
            [
                "activity_year,loan_purpose,action_taken,loan_amount,income,state_code,county_code",
                *[f"2025,1,1,{index},100,CA,06001" for index in range(10)],
            ]
        ),
        encoding="utf-8",
    )
    target = tmp_path / "dbt" / "target"
    target.mkdir(parents=True)
    (target / "manifest.json").write_text('{"sources":{},"nodes":{}}', encoding="utf-8")
    (target / "run_results.json").write_text("{}", encoding="utf-8")
    request = DataOperationRequest(
        database_path=tmp_path / "target.duckdb",
        dbt_manifest_path=target / "manifest.json",
        dbt_run_results_path=target / "run_results.json",
        observed_at=datetime(2026, 6, 10, 0, 0, tzinfo=UTC),
    )

    def approve(proposal: RecoveryProposal) -> Approval:
        assert request.observed_at is not None
        return Approval(
            approval_id="approval_target_failure",
            incident_id=proposal.incident_id,
            status=ApprovalStatus.APPROVED,
            requested_by="data-platform",
            requested_at=request.observed_at,
            approved_by="data-owner",
            approved_at=request.observed_at,
            requested_actions=proposal.target_actions,
            recovery_proposal=proposal,
        )

    def fail_target_validation(_request: DataOperationRequest) -> str:
        raise DataOperationError(
            "dbt failed",
            context={
                "run_target_path": str(tmp_path / "failed-run"),
                "return_code": 1,
            },
        )

    lock_calls: list[tuple[Path, bool]] = []

    def track_prior_projection_lock(
        directory: Path, *, exclusive: bool
    ) -> AbstractContextManager[None]:
        lock_calls.append((directory, exclusive))
        return artifact_projection_lock(directory, exclusive=exclusive)

    monkeypatch.setattr(
        _recovery_failure,
        "artifact_projection_lock",
        track_prior_projection_lock,
    )

    result = evaluate_volume_drop_vertical_slice(
        request=request,
        source_paths=(source_path,),
        workspace=tmp_path / "run",
        approve=approve,
        validate_candidate=lambda _request: "sha256:candidate",
        validate_target=fail_target_validation,
    )

    _assert_committed_recovery(request, result)
    assert result.post_recovery_case.case_name == "recovery_dbt_failure"
    assert "failure:DataOperationError" in result.post_recovery_case.evidence_refs
    assert "dbt failed" in result.post_recovery_case.evidence_refs
    assert result.target_dbt_failure == "dbt failed"
    assert result.target_dbt_failure_context == {
        "run_target_path": str(tmp_path / "failed-run"),
        "return_code": 1,
    }
    assert result.post_recovery_case.artifact_projection_ids == [
        artifact_projection_id(
            request.dbt_manifest_path,
            request.dbt_run_results_path,
        )
    ]
    assert (
        f"failed-run:{tmp_path / 'failed-run'}"
        in result.post_recovery_case.evidence_refs
    )
    assert (request.dbt_manifest_path.parent, False) in lock_calls


@pytest.mark.integration
def test_post_promotion_data_operation_failure_reports_actual_current_projection(
    tmp_path: Path,
) -> None:
    """Promotion 뒤 domain failure는 prior가 아닌 actual current evidence를 남긴다."""

    source_path, request = _volume_drop_fixture(tmp_path / "fixture")
    prior_projection_id = artifact_projection_id(
        request.dbt_manifest_path,
        request.dbt_run_results_path,
    )
    promoted_projection_id: str | None = None

    def fail_after_promotion(target_request: DataOperationRequest) -> str:
        nonlocal promoted_projection_id
        run_target = tmp_path / "promoted-run"
        run_target.mkdir()
        run_manifest = run_target / "manifest.json"
        run_results = run_target / "run_results.json"
        run_manifest.write_text("promoted-manifest", encoding="utf-8")
        run_results.write_text("promoted-results", encoding="utf-8")
        promoted_projection_id = artifact_projection_id(
            run_manifest,
            run_results,
        )
        promote_dbt_artifacts(
            DbtBuildResult(
                command=["dbt", "build"],
                return_code=0,
                manifest_path=run_manifest,
                run_results_path=run_results,
                projection_id=promoted_projection_id,
                succeeded=True,
            ),
            target_request,
        )
        raise DataOperationError(
            "post-promotion observation failed",
            context={"run_target_path": str(run_target)},
        )

    result = evaluate_volume_drop_vertical_slice(
        request=request,
        source_paths=(source_path,),
        workspace=tmp_path / "run",
        approve=_approved,
        validate_candidate=lambda _request: "sha256:candidate",
        validate_target=fail_after_promotion,
        sample_fraction=0.1,
    )

    assert promoted_projection_id is not None
    assert result.post_recovery_case.artifact_projection_ids == [promoted_projection_id]
    assert prior_projection_id not in result.post_recovery_case.artifact_projection_ids
    assert result.post_recovery_case.reconciliation_action == "resume_verification"


def _volume_drop_dbt_fixture(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[Path, DataOperationRequest, Callable[[DataOperationRequest], str]]:
    source_path = tmp_path / "year_2025.csv"
    rows = [f"2025,1,1,{300000 + index},{100 + index},CA,06001" for index in range(10)]
    source_path.write_text(
        "\n".join(
            [
                "activity_year,loan_purpose,action_taken,loan_amount,income,state_code,county_code",
                *rows,
            ]
        ),
        encoding="utf-8",
    )
    target = tmp_path / "dbt" / "target"
    target.mkdir(parents=True)
    (target / "manifest.json").write_text(
        '{"sources":{"source.hmda_reliability.raw.hmda_loans":{"name":"hmda_loans","schema":"raw","resource_type":"source","depends_on":{"nodes":[]}}},"nodes":{}}',
        encoding="utf-8",
    )
    (target / "run_results.json").write_text("{}", encoding="utf-8")
    request = DataOperationRequest(
        database_path=tmp_path / "target.duckdb",
        source_root=tmp_path,
        dbt_manifest_path=target / "manifest.json",
        dbt_run_results_path=target / "run_results.json",
        dbt_run_target_path=target / "runs",
        observed_at=datetime(2026, 6, 10, 0, 0, tzinfo=UTC),
    )

    def run_dbt_stub(*args: object, **kwargs: object) -> CompletedProcess[str]:
        raw_command = args[0]
        assert isinstance(raw_command, list)
        command = [str(part) for part in raw_command]
        target_path = Path(command[command.index("--target-path") + 1])
        target_path.mkdir(parents=True, exist_ok=True)
        environment = kwargs.get("env")
        assert isinstance(environment, dict)
        duckdb_path = environment.get("HMDA_RELIABILITY_DUCKDB_PATH")
        assert isinstance(duckdb_path, str | Path)
        database_path = Path(duckdb_path)
        run_kind = "candidate" if database_path.name == "candidate.duckdb" else "target"
        with DuckDBConnectionManager(database_path) as connection:
            row_count = connection.execute(
                "SELECT count(*) FROM raw.hmda_loans WHERE activity_year = 2025"
            ).fetchone()
        assert row_count == (10,)
        (target_path / "manifest.json").write_text(
            f'{{"metadata":{{"run":"{run_kind}"}},"nodes":{{}},"sources":{{}}}}',
            encoding="utf-8",
        )
        (target_path / "run_results.json").write_text(
            f'{{"metadata":{{"run":"{run_kind}"}},"results":[]}}',
            encoding="utf-8",
        )
        return CompletedProcess[str](command, 0, "", "")

    monkeypatch.setattr(subprocess, "run", run_dbt_stub)

    def validate_candidate(candidate_request: DataOperationRequest) -> str:
        projection_before_run = artifact_projection_id(
            request.dbt_manifest_path,
            request.dbt_run_results_path,
        )
        result = run_dbt_build(candidate_request)
        assert (
            artifact_projection_id(
                request.dbt_manifest_path,
                request.dbt_run_results_path,
            )
            == projection_before_run
        )
        return result.projection_id

    return source_path, request, validate_candidate


def _volume_drop_fixture(tmp_path: Path) -> tuple[Path, DataOperationRequest]:
    source_path = tmp_path / "year_2025.csv"
    source_path.parent.mkdir(parents=True)
    source_path.write_text(
        "\n".join(
            [
                "activity_year,loan_purpose,action_taken,loan_amount,income,state_code,county_code",
                *[f"2025,1,1,{index},100,CA,06001" for index in range(10)],
            ]
        ),
        encoding="utf-8",
    )
    target = tmp_path / "dbt" / "target"
    target.mkdir(parents=True)
    (target / "manifest.json").write_text('{"sources":{},"nodes":{}}', encoding="utf-8")
    (target / "run_results.json").write_text("{}", encoding="utf-8")
    return source_path, DataOperationRequest(
        database_path=tmp_path / "target.duckdb",
        source_root=tmp_path,
        dbt_manifest_path=target / "manifest.json",
        dbt_run_results_path=target / "run_results.json",
        observed_at=datetime(2026, 6, 10, 0, 0, tzinfo=UTC),
    )


def _approved(proposal: RecoveryProposal) -> Approval:
    approved_at = datetime(2026, 6, 10, 0, 0, tzinfo=UTC)
    return Approval(
        approval_id="approval_volume_drop",
        incident_id=proposal.incident_id,
        status=ApprovalStatus.APPROVED,
        requested_by="data-platform",
        requested_at=approved_at,
        approved_by="data-owner",
        approved_at=approved_at,
        requested_actions=proposal.target_actions,
        recovery_proposal=proposal,
    )
