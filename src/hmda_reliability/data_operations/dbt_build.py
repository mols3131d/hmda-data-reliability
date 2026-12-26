"""단일 dbt 실행의 전용 디렉터리와 프로세스 수명을 관리한다."""

from __future__ import annotations

import os
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from subprocess import CompletedProcess

from hmda_reliability.data_operations.errors import DataOperationError

_DBT_BUILD_TIMEOUT_SECONDS = 300
_CANONICAL_DBT_DIR = Path(__file__).resolve().parents[3] / "dbt"


def canonical_dbt_directory(project_dir: Path, profiles_dir: Path) -> Path:
    """품질 검사의 원천과 빌드 대상이 일치하도록 저장소 설정만 허용한다."""
    for path in (project_dir, profiles_dir):
        if path != Path("dbt") and path.resolve() != _CANONICAL_DBT_DIR:
            message = (
                "quality-gated build는 canonical dbt configuration을 사용해야 합니다: "
                f"project_dir={_CANONICAL_DBT_DIR}, "
                f"profiles_dir={_CANONICAL_DBT_DIR}"
            )
            raise ValueError(message)
    return _CANONICAL_DBT_DIR


@dataclass(frozen=True)
class DbtRun:
    """하나의 명령과 그 실행에서만 읽을 후보 경로를 함께 보존한다."""

    database_path: Path
    target_path: Path
    command: list[str]

    @classmethod
    def prepare(
        cls,
        *,
        database_path: Path,
        target_root: Path,
        project_dir: Path,
        profiles_dir: Path,
    ) -> DbtRun:
        target_path = _create_run_target(target_root)
        command = [
            "dbt",
            "build",
            "--project-dir",
            str(project_dir),
            "--profiles-dir",
            str(profiles_dir),
            "--target-path",
            str(target_path),
        ]
        return cls(database_path, target_path, command)

    def execute(self) -> CompletedProcess[str]:
        """DB 잠금 안에서 실행한다. 종료 코드와 파일은 잠금 해제 후 판정한다."""
        env = os.environ.copy()
        env["HMDA_RELIABILITY_DUCKDB_PATH"] = str(self.database_path)
        env["DBT_SEND_ANONYMOUS_USAGE_STATS"] = "false"
        try:
            return subprocess.run(
                self.command,
                check=False,
                capture_output=True,
                env=env,
                text=True,
                timeout=_DBT_BUILD_TIMEOUT_SECONDS,
            )
        except subprocess.TimeoutExpired as exc:
            msg = (
                f"dbt build 실행 시간이 {_DBT_BUILD_TIMEOUT_SECONDS}초를 초과했습니다."
            )
            raise DataOperationError(
                msg,
                context={
                    "command": self.command,
                    "run_target_path": str(self.target_path),
                    "timeout_seconds": _DBT_BUILD_TIMEOUT_SECONDS,
                },
            ) from exc
        except OSError as exc:
            msg = "dbt build 프로세스를 시작할 수 없습니다."
            raise DataOperationError(
                msg,
                context={
                    "command": self.command,
                    "run_target_path": str(self.target_path),
                    "os_error": str(exc),
                },
            ) from exc

    def check_exit(self, result: CompletedProcess[str]) -> None:
        if result.returncode != 0:
            stderr_lines = result.stderr.strip().splitlines()
            stderr = stderr_lines[-1][:500] if stderr_lines else "출력 없음"
            msg = (
                "dbt build 실행에 실패했습니다: "
                f"return_code={result.returncode}, stderr={stderr}"
            )
            raise DataOperationError(
                msg,
                context={
                    "command": self.command,
                    "return_code": result.returncode,
                    "run_target_path": str(self.target_path),
                    "stderr": result.stderr,
                },
            )


def _create_run_target(target_root: Path) -> Path:
    """각 dbt build가 이전/current artifact와 섞이지 않는 고유 target을 만든다."""

    try:
        target_root.mkdir(parents=True, exist_ok=True)
        return Path(tempfile.mkdtemp(prefix="run-", dir=target_root))
    except OSError as exc:
        msg = f"dbt run target을 준비할 수 없습니다: {target_root}"
        raise DataOperationError(msg) from exc
