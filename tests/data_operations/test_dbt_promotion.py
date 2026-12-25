"""검증한 후보의 재확인과 현재 파일 쌍 교체·복구를 검증한다."""

import subprocess
import threading
from pathlib import Path
from subprocess import CompletedProcess

import pytest

import hmda_reliability.data_platform.artifacts as artifacts
from hmda_reliability.data_operations import (
    DataOperationError,
    DataOperationRequest,
    DbtBuildResult,
    runner,
)
from hmda_reliability.data_platform.artifacts import (
    artifact_projection_id,
    artifact_projection_lock,
)


@pytest.mark.component
def test_promotion_uses_the_verified_run_artifacts_after_a_later_run(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """A 결과는 B 실행 뒤에도 A bytes를 current projection으로 승격한다."""

    request = _request(tmp_path)
    run_number = 0

    def write_artifacts(command: list[str], **kwargs: object) -> CompletedProcess[str]:
        nonlocal run_number
        run_number += 1
        run_target = Path(command[-1])
        run_target.joinpath("manifest.json").write_text(
            f"manifest-{run_number}", encoding="utf-8"
        )
        run_target.joinpath("run_results.json").write_text(
            f"results-{run_number}", encoding="utf-8"
        )
        return CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(subprocess, "run", write_artifacts)

    first_result = runner.run_dbt_build(request)
    second_result = runner.run_dbt_build(request)
    runner.promote_dbt_artifacts(first_result, request)

    assert first_result.manifest_path != second_result.manifest_path
    assert request.dbt_manifest_path.read_text(encoding="utf-8") == "manifest-1"
    assert request.dbt_run_results_path.read_text(encoding="utf-8") == "results-1"


@pytest.mark.component
@pytest.mark.parametrize("artifact_field", ["manifest_path", "run_results_path"])
def test_promotion_rejects_artifacts_changed_after_verification(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    artifact_field: str,
) -> None:
    """어느 artifact만 바뀌어도 stale result를 거부하고 current pair를 보존한다."""

    request = _request(tmp_path)
    old_manifest = b'{"run": "last-known-good"}\n'
    old_results = b'{"results": [{"status": "success"}]}\n'
    request.dbt_manifest_path.write_bytes(old_manifest)
    request.dbt_run_results_path.write_bytes(old_results)

    def write_artifacts(command: list[str], **kwargs: object) -> CompletedProcess[str]:
        run_target = Path(command[-1])
        run_target.joinpath("manifest.json").write_text(
            '{"run": "candidate"}', encoding="utf-8"
        )
        run_target.joinpath("run_results.json").write_text(
            '{"results": [{"status": "success"}]}', encoding="utf-8"
        )
        return CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(subprocess, "run", write_artifacts)
    result = runner.run_dbt_build(request)
    getattr(result, artifact_field).write_text('{"changed": true}', encoding="utf-8")

    with pytest.raises(DataOperationError, match="projection"):
        runner.promote_dbt_artifacts(result, request)

    assert request.dbt_manifest_path.read_bytes() == old_manifest
    assert request.dbt_run_results_path.read_bytes() == old_results
    assert not list(tmp_path.glob("*.next"))
    assert not list(tmp_path.glob("*.previous"))


@pytest.mark.component
def test_promotion_wraps_artifact_byte_read_failure_and_preserves_current(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Promotion read I/O failure는 raw OSError 없이 current pair를 보존한다."""

    request = _request(tmp_path)
    request.dbt_manifest_path.write_text("old-manifest", encoding="utf-8")
    request.dbt_run_results_path.write_text("old-results", encoding="utf-8")
    run_target = tmp_path / "verified-run"
    run_target.mkdir()
    manifest_path = run_target / "manifest.json"
    run_results_path = run_target / "run_results.json"
    manifest_path.write_text("new-manifest", encoding="utf-8")
    run_results_path.write_text("new-results", encoding="utf-8")
    result = _build_result(manifest_path, run_results_path)
    original_read_bytes = Path.read_bytes

    def fail_verified_manifest_read(path: Path) -> bytes:
        if path == manifest_path:
            raise OSError("artifact bytes unavailable")
        return original_read_bytes(path)

    monkeypatch.setattr(Path, "read_bytes", fail_verified_manifest_read)

    with pytest.raises(DataOperationError, match="artifact") as error:
        runner.promote_dbt_artifacts(result, request)

    assert error.value.context["run_target_path"] == str(run_target)
    assert error.value.context["artifact_path"] == str(manifest_path)
    assert request.dbt_manifest_path.read_text(encoding="utf-8") == "old-manifest"
    assert request.dbt_run_results_path.read_text(encoding="utf-8") == "old-results"


@pytest.mark.component
def test_promotion_rejects_pair_boundary_collision(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """개별 artifact 경계를 바꾼 동일 concatenation bytes는 승격하지 않는다."""

    request = _request(tmp_path)

    def write_artifacts(command: list[str], **kwargs: object) -> CompletedProcess[str]:
        run_target = Path(command[-1])
        run_target.joinpath("manifest.json").write_text("{} ", encoding="utf-8")
        run_target.joinpath("run_results.json").write_text("{}", encoding="utf-8")
        return CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(subprocess, "run", write_artifacts)
    result = runner.run_dbt_build(request)
    result.manifest_path.write_text("{}", encoding="utf-8")
    result.run_results_path.write_text(" {}", encoding="utf-8")

    with pytest.raises(DataOperationError, match="projection"):
        runner.promote_dbt_artifacts(result, request)

    assert not request.dbt_manifest_path.exists()
    assert not request.dbt_run_results_path.exists()


@pytest.mark.component
def test_concurrent_promotions_do_not_cross_artifact_pairs(tmp_path: Path) -> None:
    """동시 promotion은 manifest/run-results를 서로 다른 run으로 섞지 않는다."""

    request = _request(tmp_path)
    first_run = tmp_path / "first-run"
    second_run = tmp_path / "second-run"
    first_run.mkdir()
    second_run.mkdir()
    first_manifest = first_run / "manifest.json"
    first_results = first_run / "run_results.json"
    second_manifest = second_run / "manifest.json"
    second_results = second_run / "run_results.json"
    first_manifest.write_text("manifest-first", encoding="utf-8")
    first_results.write_text("results-first", encoding="utf-8")
    second_manifest.write_text("manifest-second", encoding="utf-8")
    second_results.write_text("results-second", encoding="utf-8")
    first_result = _build_result(first_manifest, first_results)
    second_result = _build_result(second_manifest, second_results)
    barrier = threading.Barrier(2)
    errors: list[BaseException] = []

    def promote(result: DbtBuildResult) -> None:
        try:
            barrier.wait()
            runner.promote_dbt_artifacts(result, request)
        except BaseException as exc:
            errors.append(exc)

    first_thread = threading.Thread(target=promote, args=(first_result,))
    second_thread = threading.Thread(target=promote, args=(second_result,))
    first_thread.start()
    second_thread.start()
    first_thread.join()
    second_thread.join()

    assert errors == []
    current_pair = (
        request.dbt_manifest_path.read_text(encoding="utf-8"),
        request.dbt_run_results_path.read_text(encoding="utf-8"),
    )
    assert current_pair in {
        ("manifest-first", "results-first"),
        ("manifest-second", "results-second"),
    }


@pytest.mark.component
def test_promotion_rechecks_artifacts_after_waiting_for_lock(tmp_path: Path) -> None:
    """Lock 대기 중 검증 artifact가 바뀌면 promotion은 거부한다."""

    request = _request(tmp_path)
    run_target = tmp_path / "run"
    run_target.mkdir()
    manifest_path = run_target / "manifest.json"
    run_results_path = run_target / "run_results.json"
    manifest_path.write_text("manifest", encoding="utf-8")
    run_results_path.write_text("results", encoding="utf-8")
    result = _build_result(manifest_path, run_results_path)
    promotion_started = threading.Event()
    errors: list[BaseException] = []

    def promote() -> None:
        promotion_started.set()
        try:
            runner.promote_dbt_artifacts(result, request)
        except BaseException as exc:
            errors.append(exc)

    with artifact_projection_lock(request.dbt_manifest_path.parent, exclusive=True):
        thread = threading.Thread(target=promote)
        thread.start()
        assert promotion_started.wait(timeout=1)
        manifest_path.write_text("changed", encoding="utf-8")
    thread.join()

    assert len(errors) == 1
    assert isinstance(errors[0], DataOperationError)
    assert not request.dbt_manifest_path.exists()
    assert not request.dbt_run_results_path.exists()


@pytest.mark.component
def test_promotion_lock_failure_preserves_failed_run_context(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Promotion lock 실패도 verified run artifact 위치를 보존한다."""

    request = _request(tmp_path)
    run_target = tmp_path / "run"
    run_target.mkdir()
    manifest_path = run_target / "manifest.json"
    run_results_path = run_target / "run_results.json"
    manifest_path.write_text("manifest", encoding="utf-8")
    run_results_path.write_text("results", encoding="utf-8")

    def fail_lock(*args: object, **kwargs: object) -> None:
        raise artifacts.ArtifactProjectionLockError("lock failed")

    monkeypatch.setattr(runner, "artifact_projection_lock", fail_lock)

    with pytest.raises(DataOperationError, match="lock") as error:
        runner.promote_dbt_artifacts(
            _build_result(manifest_path, run_results_path),
            request,
        )

    assert error.value.context["run_target_path"] == str(run_target)


@pytest.mark.component
def test_promotion_release_failure_reports_committed_current_pair(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Commit 뒤 lock release failure는 promoted pair와 domain error를 함께 보존한다."""

    request = _request(tmp_path)
    request.dbt_manifest_path.write_text("old-manifest", encoding="utf-8")
    request.dbt_run_results_path.write_text("old-results", encoding="utf-8")
    run_target = tmp_path / "run"
    run_target.mkdir()
    manifest_path = run_target / "manifest.json"
    run_results_path = run_target / "run_results.json"
    manifest_path.write_text("new-manifest", encoding="utf-8")
    run_results_path.write_text("new-results", encoding="utf-8")
    result = _build_result(manifest_path, run_results_path)
    original_flock = artifacts.fcntl.flock

    def fail_unlock(file_descriptor: int, operation: int) -> None:
        if operation == artifacts.fcntl.LOCK_UN:
            raise OSError("cannot release artifact lock")
        original_flock(file_descriptor, operation)

    monkeypatch.setattr(artifacts.fcntl, "flock", fail_unlock)

    with pytest.raises(DataOperationError, match="lock") as error:
        runner.promote_dbt_artifacts(result, request)

    assert error.value.context["run_target_path"] == str(run_target)
    assert "승격 후" in str(error.value) and "해제" in str(error.value)
    assert request.dbt_manifest_path.read_text(encoding="utf-8") == "new-manifest"
    assert request.dbt_run_results_path.read_text(encoding="utf-8") == "new-results"


@pytest.mark.component
def test_artifact_promotion_restores_pair_when_second_replace_fails(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Partial promotion failure는 last-known-good artifact pair를 복구한다."""

    request = _request(tmp_path)
    request.dbt_manifest_path.write_text("old-manifest", encoding="utf-8")
    request.dbt_run_results_path.write_text("old-results", encoding="utf-8")
    run_target = tmp_path / "run"
    run_target.mkdir()
    run_manifest = run_target / "manifest.json"
    run_results = run_target / "run_results.json"
    run_manifest.write_text("new-manifest", encoding="utf-8")
    run_results.write_text("new-results", encoding="utf-8")
    original_replace = Path.replace

    def fail_second_replace(path: Path, target: Path) -> Path:
        if path.name == "run_results.json.next":
            raise OSError("simulated replace failure")
        return original_replace(path, target)

    monkeypatch.setattr(Path, "replace", fail_second_replace)

    with pytest.raises(DataOperationError, match="승격"):
        runner.promote_dbt_artifacts(_build_result(run_manifest, run_results), request)

    assert request.dbt_manifest_path.read_text(encoding="utf-8") == "old-manifest"
    assert request.dbt_run_results_path.read_text(encoding="utf-8") == "old-results"


@pytest.mark.component
def test_artifact_backup_cleanup_failure_preserves_committed_pair(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Commit 뒤 backup cleanup 오류는 current artifact pair를 rollback하지 않는다."""

    request = _request(tmp_path)
    request.dbt_manifest_path.write_text("old-manifest", encoding="utf-8")
    request.dbt_run_results_path.write_text("old-results", encoding="utf-8")
    run_target = tmp_path / "run"
    run_target.mkdir()
    run_manifest = run_target / "manifest.json"
    run_results = run_target / "run_results.json"
    run_manifest.write_text("new-manifest", encoding="utf-8")
    run_results.write_text("new-results", encoding="utf-8")
    original_unlink = Path.unlink
    cleanup_count = 0

    def fail_second_cleanup(path: Path, missing_ok: bool = False) -> None:
        nonlocal cleanup_count
        if path.suffix == ".previous":
            cleanup_count += 1
            if cleanup_count == 4:
                raise OSError("simulated cleanup failure")
        original_unlink(path, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", fail_second_cleanup)

    runner.promote_dbt_artifacts(_build_result(run_manifest, run_results), request)

    assert request.dbt_manifest_path.read_text(encoding="utf-8") == "new-manifest"
    assert request.dbt_run_results_path.read_text(encoding="utf-8") == "new-results"


def _request(tmp_path: Path) -> DataOperationRequest:
    return DataOperationRequest(
        database_path=tmp_path / "warehouse.duckdb",
        dbt_manifest_path=tmp_path / "manifest.json",
        dbt_run_results_path=tmp_path / "run_results.json",
        dbt_run_target_path=tmp_path / "runs" / "current",
    )


def _build_result(manifest_path: Path, run_results_path: Path) -> DbtBuildResult:
    return DbtBuildResult(
        command=["dbt", "build"],
        return_code=0,
        manifest_path=manifest_path,
        run_results_path=run_results_path,
        projection_id=artifact_projection_id(manifest_path, run_results_path),
        succeeded=True,
    )
