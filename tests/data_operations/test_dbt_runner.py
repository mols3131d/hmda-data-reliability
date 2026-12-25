"""dbt 실행 준비, 잠금 안의 품질 재검사와 후보 검증을 확인한다."""

import fcntl
import subprocess
from contextlib import contextmanager
from pathlib import Path
from subprocess import CompletedProcess, TimeoutExpired

import pytest

from hmda_reliability.data_operations import (
    DataOperationError,
    DataOperationRequest,
    runner,
)
from hmda_reliability.data_platform.duckdb import DuckDBMutationLockError
from hmda_reliability.reliability import QualityGateError


@pytest.mark.component
def test_run_dbt_build_requires_artifacts(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """종료 코드 0이어도 artifact가 없으면 실패한다."""

    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *args, **kwargs: CompletedProcess(args[0], 0, "", ""),
    )

    with pytest.raises(DataOperationError, match="artifact") as error:
        runner.run_dbt_build(_request(tmp_path))

    assert (
        Path(error.value.context["run_target_path"]).parent
        == _request(tmp_path).dbt_run_target_path
    )
    assert error.value.context["invalid_artifact_paths"]


@pytest.mark.component
def test_run_dbt_build_wraps_timeout(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """dbt 제한 시간 초과를 데이터 작업 오류로 변환한다."""

    def raise_timeout(*args: object, **kwargs: object) -> CompletedProcess[str]:
        assert kwargs["timeout"] == 300
        raise TimeoutExpired(cmd="dbt build", timeout=300)

    monkeypatch.setattr(subprocess, "run", raise_timeout)

    with pytest.raises(DataOperationError, match="시간") as error:
        runner.run_dbt_build(_request(tmp_path))

    assert error.value.context["command"][0:2] == ["dbt", "build"]
    assert error.value.context["timeout_seconds"] == 300
    assert (
        Path(error.value.context["run_target_path"]).parent
        == _request(tmp_path).dbt_run_target_path
    )


@pytest.mark.component
def test_run_dbt_build_wraps_process_start_failure(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    def fail_process_start(*args: object, **kwargs: object) -> CompletedProcess[str]:
        raise FileNotFoundError("dbt executable unavailable")

    monkeypatch.setattr(subprocess, "run", fail_process_start)

    with pytest.raises(DataOperationError, match="프로세스") as error:
        runner.run_dbt_build(_request(tmp_path))

    assert error.value.context["command"][0:2] == ["dbt", "build"]
    assert error.value.context["os_error"] == "dbt executable unavailable"
    assert isinstance(error.value.__cause__, FileNotFoundError)
    assert (
        Path(error.value.context["run_target_path"]).parent
        == _request(tmp_path).dbt_run_target_path
    )


@pytest.mark.component
def test_run_dbt_build_includes_last_stderr_line(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """dbt 실패 원인의 마지막 줄을 데이터 작업 오류에 포함한다."""

    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *args, **kwargs: CompletedProcess(
            args[0],
            1,
            "",
            "상세 stack trace\nprofiles.yml을 찾을 수 없습니다.",
        ),
    )

    with pytest.raises(
        DataOperationError, match="profiles.yml을 찾을 수 없습니다"
    ) as error:
        runner.run_dbt_build(_request(tmp_path))

    assert error.value.context["return_code"] == 1
    assert (
        Path(error.value.context["run_target_path"]).parent
        == _request(tmp_path).dbt_run_target_path
    )
    assert error.value.context["command"][0:2] == ["dbt", "build"]


@pytest.mark.component
def test_run_dbt_build_rejects_preexisting_artifacts(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """이전 current artifact를 이번 실행 결과로 인정하거나 삭제하지 않는다."""

    request = _request(tmp_path)
    request.dbt_manifest_path.write_text("stale", encoding="utf-8")
    request.dbt_run_results_path.write_text("stale", encoding="utf-8")
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *args, **kwargs: CompletedProcess(args[0], 0, "", ""),
    )

    with pytest.raises(DataOperationError, match="artifact"):
        runner.run_dbt_build(request)

    assert request.dbt_manifest_path.read_text(encoding="utf-8") == "stale"
    assert request.dbt_run_results_path.read_text(encoding="utf-8") == "stale"


@pytest.mark.component
def test_run_dbt_build_fails_when_run_target_cannot_be_cleared(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Run target root 생성 실패는 dbt 실행 전에 중단한다."""

    request = _request(tmp_path)

    def fail_mkdir(*args: object, **kwargs: object) -> None:
        raise OSError("cannot create run target")

    monkeypatch.setattr(Path, "mkdir", fail_mkdir)

    with pytest.raises(DataOperationError, match="준비"):
        runner.run_dbt_build(request)


@pytest.mark.component
def test_run_dbt_build_returns_verified_artifacts(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """이번 실행에서 생성된 artifact만 성공 결과로 반환한다."""

    request = _request(tmp_path)

    def write_artifacts(command: list[str], **kwargs: object) -> CompletedProcess[str]:
        run_target = Path(command[-1])
        run_target.joinpath("manifest.json").write_text(
            '{"run": "current"}', encoding="utf-8"
        )
        run_target.joinpath("run_results.json").write_text(
            '{"run": "current"}', encoding="utf-8"
        )
        return CompletedProcess(["dbt", "build"], 0, "", "")

    monkeypatch.setattr(subprocess, "run", write_artifacts)

    result = runner.run_dbt_build(request)

    assert result.succeeded
    assert result.manifest_path.parent.parent == request.dbt_run_target_path
    assert result.run_results_path.parent == result.manifest_path.parent
    assert result.projection_id.startswith("sha256:")
    assert not request.dbt_manifest_path.exists()
    runner.promote_dbt_artifacts(result, request)
    assert request.dbt_manifest_path.read_text(encoding="utf-8") == '{"run": "current"}'
    assert (
        request.dbt_run_results_path.read_text(encoding="utf-8") == '{"run": "current"}'
    )


@pytest.mark.component
def test_run_dbt_build_holds_database_mutation_lock_during_process(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """dbt subprocess는 target database mutation lock 안에서 실행된다."""

    request = _request(tmp_path)
    lock_held = False

    @contextmanager
    def observe_lock(database_path: str | Path | None):
        nonlocal lock_held
        assert Path(database_path or "") == request.database_path
        lock_held = True
        try:
            yield
        finally:
            lock_held = False

    def write_artifacts(command: list[str], **kwargs: object) -> CompletedProcess[str]:
        assert lock_held
        run_target = Path(command[-1])
        run_target.joinpath("manifest.json").write_text("manifest", encoding="utf-8")
        run_target.joinpath("run_results.json").write_text("results", encoding="utf-8")
        return CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(runner, "database_mutation_lock", observe_lock)
    monkeypatch.setattr(subprocess, "run", write_artifacts)

    result = runner.run_dbt_build(request)

    assert result.succeeded
    assert not lock_held


@pytest.mark.component
def test_run_dbt_build_does_not_start_process_when_mutation_lock_fails(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Mutation lock failure는 dbt process 시작 전에 domain error로 변환된다."""

    request = _request(tmp_path)
    process_started = False

    @contextmanager
    def fail_lock(database_path: str | Path | None):
        del database_path
        raise DuckDBMutationLockError("cannot acquire mutation lock")
        yield

    def fail_if_started(*args: object, **kwargs: object) -> CompletedProcess[str]:
        nonlocal process_started
        process_started = True
        raise AssertionError("dbt process must not start")

    monkeypatch.setattr(runner, "database_mutation_lock", fail_lock)
    monkeypatch.setattr(subprocess, "run", fail_if_started)

    with pytest.raises(DataOperationError, match="mutation lock") as error:
        runner.run_dbt_build(request)

    assert not process_started
    assert error.value.context["database_path"] == str(request.database_path)


@pytest.mark.component
def test_mutation_unlock_failure_after_process_preserves_run_target(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    request = _request(tmp_path)
    flock = fcntl.flock

    def fail_unlock(fd: int, operation: int) -> None:
        if operation == fcntl.LOCK_UN:
            raise OSError("cannot release mutation lock")
        flock(fd, operation)

    def write_artifacts(command: list[str], **kwargs: object) -> CompletedProcess[str]:
        target = Path(command[-1])
        (target / "manifest.json").write_bytes(b"manifest")
        (target / "run_results.json").write_bytes(b"results")
        return CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(fcntl, "flock", fail_unlock)
    monkeypatch.setattr(subprocess, "run", write_artifacts)
    with pytest.raises(DataOperationError, match="해제") as raised:
        runner.run_dbt_build(request)

    assert isinstance(raised.value.__cause__, DuckDBMutationLockError)
    target = Path(raised.value.context["run_target_path"])
    assert (target / "manifest.json").read_bytes() == b"manifest"
    assert (target / "run_results.json").read_bytes() == b"results"
    assert not request.dbt_manifest_path.exists()
    assert not request.dbt_run_results_path.exists()


@pytest.mark.component
def test_quality_gated_dbt_build_revalidates_inside_lock_before_process(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Gate task 이후 dirty state는 dbt subprocess 시작 전에 다시 차단된다."""

    request = _request(tmp_path)
    lock_held = False
    process_started = False

    @contextmanager
    def observe_lock(database_path: str | Path | None):
        nonlocal lock_held
        assert Path(database_path or "") == request.database_path
        lock_held = True
        try:
            yield
        finally:
            lock_held = False

    def fail_gate(_request: DataOperationRequest) -> None:
        assert lock_held
        raise QualityGateError("dirty partition", ["null_spike(income)"])

    def fail_if_started(*args: object, **kwargs: object) -> CompletedProcess[str]:
        nonlocal process_started
        process_started = True
        raise AssertionError("dbt process must not start")

    monkeypatch.setattr(runner, "database_mutation_lock", observe_lock)
    monkeypatch.setattr(runner, "evaluate_quality_gate", fail_gate)
    monkeypatch.setattr(subprocess, "run", fail_if_started)

    with pytest.raises(QualityGateError, match="dirty partition"):
        runner.run_quality_gated_dbt_build(request)

    assert not process_started
    assert not lock_held


@pytest.mark.component
def test_quality_gated_dbt_build_runs_gate_then_process_inside_same_lock(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """성공 경로에서도 gate와 dbt subprocess는 같은 mutation lock을 공유한다."""

    request = _request(tmp_path)
    lock_held = False
    calls: list[str] = []

    @contextmanager
    def observe_lock(database_path: str | Path | None):
        nonlocal lock_held
        assert Path(database_path or "") == request.database_path
        calls.append("acquire")
        lock_held = True
        try:
            yield
        finally:
            lock_held = False
            calls.append("release")

    def pass_gate(_request: DataOperationRequest) -> None:
        assert lock_held
        calls.append("gate")

    def write_artifacts(command: list[str], **kwargs: object) -> CompletedProcess[str]:
        assert lock_held
        calls.append("dbt")
        run_target = Path(command[-1])
        run_target.joinpath("manifest.json").write_text("manifest", encoding="utf-8")
        run_target.joinpath("run_results.json").write_text("results", encoding="utf-8")
        return CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(runner, "database_mutation_lock", observe_lock)
    monkeypatch.setattr(runner, "evaluate_quality_gate", pass_gate)
    monkeypatch.setattr(subprocess, "run", write_artifacts)

    result = runner.run_quality_gated_dbt_build(request)

    assert result.succeeded
    assert calls == ["acquire", "gate", "dbt", "release"]
    assert not lock_held


@pytest.mark.component
@pytest.mark.parametrize("field", ["dbt_project_dir", "dbt_profiles_dir"])
def test_quality_gated_dbt_build_rejects_noncanonical_dbt_configuration(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    field: str,
) -> None:
    request = _request(tmp_path).model_copy(
        update={field: tmp_path / f"alternate-{field}"},
    )
    process_started = False

    def fail_if_started(*args: object, **kwargs: object) -> CompletedProcess[str]:
        nonlocal process_started
        process_started = True
        raise AssertionError("dbt process must not start")

    monkeypatch.setattr(subprocess, "run", fail_if_started)

    with pytest.raises(ValueError, match="canonical dbt configuration"):
        runner.run_quality_gated_dbt_build(request)

    assert not process_started


@pytest.mark.component
def test_quality_gated_dbt_build_uses_repository_bundle_from_alternate_cwd(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    request = _request(tmp_path)
    alternate_cwd = tmp_path / "alternate-cwd"
    alternate_cwd.joinpath("dbt").mkdir(parents=True)
    observed_command: list[str] = []

    def write_artifacts(command: list[str], **kwargs: object) -> CompletedProcess[str]:
        observed_command.extend(command)
        run_target = Path(command[-1])
        run_target.joinpath("manifest.json").write_text("manifest", encoding="utf-8")
        run_target.joinpath("run_results.json").write_text("results", encoding="utf-8")
        return CompletedProcess(command, 0, "", "")

    monkeypatch.chdir(alternate_cwd)
    monkeypatch.setattr(runner, "evaluate_quality_gate", lambda _request: None)
    monkeypatch.setattr(subprocess, "run", write_artifacts)

    result = runner.run_quality_gated_dbt_build(request)

    repository_dbt = Path(runner.__file__).resolve().parents[3] / "dbt"
    assert result.succeeded
    assert observed_command[observed_command.index("--project-dir") + 1] == str(
        repository_dbt
    )
    assert observed_command[observed_command.index("--profiles-dir") + 1] == str(
        repository_dbt
    )


@pytest.mark.component
def test_run_dbt_build_preserves_configurable_project_and_profiles(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    project_dir = tmp_path / "alternate-project"
    profiles_dir = tmp_path / "alternate-profiles"
    request = _request(tmp_path).model_copy(
        update={
            "dbt_project_dir": project_dir,
            "dbt_profiles_dir": profiles_dir,
        },
    )
    observed_command: list[str] = []

    def write_artifacts(command: list[str], **kwargs: object) -> CompletedProcess[str]:
        observed_command.extend(command)
        run_target = Path(command[-1])
        run_target.joinpath("manifest.json").write_text("manifest", encoding="utf-8")
        run_target.joinpath("run_results.json").write_text("results", encoding="utf-8")
        return CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(subprocess, "run", write_artifacts)

    result = runner.run_dbt_build(request)

    assert result.succeeded
    assert observed_command[observed_command.index("--project-dir") + 1] == str(
        project_dir
    )
    assert observed_command[observed_command.index("--profiles-dir") + 1] == str(
        profiles_dir
    )


@pytest.mark.component
def test_run_dbt_build_wraps_artifact_byte_read_failure(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Build artifact read I/O failure는 run과 artifact를 식별하는 domain error다."""

    request = _request(tmp_path)
    request.dbt_manifest_path.write_text("last-known-good-manifest", encoding="utf-8")
    request.dbt_run_results_path.write_text("last-known-good-results", encoding="utf-8")
    original_read_bytes = Path.read_bytes
    failed_artifact_path: Path | None = None

    def write_artifacts(command: list[str], **kwargs: object) -> CompletedProcess[str]:
        run_target = Path(command[-1])
        run_target.joinpath("manifest.json").write_text("manifest", encoding="utf-8")
        run_target.joinpath("run_results.json").write_text("results", encoding="utf-8")
        return CompletedProcess(command, 0, "", "")

    def fail_run_manifest_read(path: Path) -> bytes:
        nonlocal failed_artifact_path
        if path.name == "manifest.json" and request.dbt_run_target_path in path.parents:
            failed_artifact_path = path
            raise OSError("artifact bytes unavailable")
        return original_read_bytes(path)

    monkeypatch.setattr(subprocess, "run", write_artifacts)
    monkeypatch.setattr(Path, "read_bytes", fail_run_manifest_read)

    with pytest.raises(DataOperationError, match="artifact") as error:
        runner.run_dbt_build(request)

    assert failed_artifact_path is not None
    assert error.value.context["run_target_path"] == str(failed_artifact_path.parent)
    assert error.value.context["artifact_path"] == str(failed_artifact_path)
    assert request.dbt_manifest_path.read_text(encoding="utf-8") == (
        "last-known-good-manifest"
    )
    assert request.dbt_run_results_path.read_text(encoding="utf-8") == (
        "last-known-good-results"
    )


@pytest.mark.component
def test_candidate_dbt_build_does_not_promote_artifacts(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Candidate run artifact는 current projection을 변경하지 않는다."""

    request = _request(tmp_path)
    request.dbt_manifest_path.write_text("last-known-good", encoding="utf-8")
    request.dbt_run_results_path.write_text("last-known-good", encoding="utf-8")

    def write_artifacts(command: list[str], **kwargs: object) -> CompletedProcess[str]:
        run_target = Path(command[-1])
        run_target.joinpath("manifest.json").write_text("candidate", encoding="utf-8")
        run_target.joinpath("run_results.json").write_text(
            "candidate", encoding="utf-8"
        )
        return CompletedProcess(["dbt", "build"], 0, "", "")

    monkeypatch.setattr(subprocess, "run", write_artifacts)

    result = runner.run_dbt_build(request)

    assert result.manifest_path.read_text(encoding="utf-8") == "candidate"
    assert request.dbt_manifest_path.read_text(encoding="utf-8") == "last-known-good"
    assert request.dbt_run_results_path.read_text(encoding="utf-8") == "last-known-good"


@pytest.mark.component
def test_build_dbt_command_structures_arguments(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """공개 진입점에서 고유 실행 경로와 DB가 실제 명령에 전달된다."""

    request = _request(tmp_path)

    def observe(
        command: list[str], *, env: dict[str, str], **kwargs: object
    ) -> CompletedProcess[str]:
        target = Path(command[-1])
        assert target.parent == request.dbt_run_target_path
        assert target.is_dir()
        assert command == [
            "dbt",
            "build",
            "--project-dir",
            str(request.dbt_project_dir),
            "--profiles-dir",
            str(request.dbt_profiles_dir),
            "--target-path",
            str(target),
        ]
        assert env["HMDA_RELIABILITY_DUCKDB_PATH"] == str(request.database_path)
        assert env["DBT_SEND_ANONYMOUS_USAGE_STATS"] == "false"
        (target / "manifest.json").write_text("manifest")
        (target / "run_results.json").write_text("results")
        return CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(subprocess, "run", observe)
    result = runner.run_dbt_build(request)
    assert result.command[-1] == str(result.manifest_path.parent)


def _request(tmp_path: Path) -> DataOperationRequest:
    return DataOperationRequest(
        database_path=tmp_path / "warehouse.duckdb",
        dbt_manifest_path=tmp_path / "manifest.json",
        dbt_run_results_path=tmp_path / "run_results.json",
        dbt_run_target_path=tmp_path / "runs" / "current",
    )
