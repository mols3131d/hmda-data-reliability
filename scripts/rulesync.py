#!/usr/bin/env python3
"""Run Rulesync and validate repository-local projections."""

from __future__ import annotations

import argparse
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

from _commands import run_npm_exec

REPO_ROOT = Path(__file__).resolve().parents[1]
_STALE_PROJECTION_NOTICE = (
    "info: Rulesync preserves existing projections on generate. "
    "If you removed project skills or switched to global assets, please review and "
    "prune stale target directories manually."
)

_SOURCE_ACTIONS: dict[str, tuple[str, ...]] = {
    "install": ("install", "--frozen"),
    "update": ("install", "--update"),
}
_ACTIONS: dict[str, tuple[str, ...]] = {
    "preview": ("generate", "--dry-run"),
    "generate": ("generate",),
    "check": ("generate", "--check"),
    "doctor": ("doctor", "--strict"),
}


def _run(args: Sequence[str]) -> int:
    """Rulesync CLI 바이너리를 npm exec 경유로 저장소 루트에서 실행한다.

    Args:
        args: `rulesync` 하위 명령어 및 플래그 시퀀스 (예: `("generate", "--check")`).

    Returns:
        프로세스 종료 코드 (성공 시 0).
    """
    return run_npm_exec("rulesync@45.0.0", "rulesync", args, cwd=REPO_ROOT)


def _tracked_diff() -> str:
    """저장소 내 Git 추적 파일들의 diff 출력을 반환한다.

    `validate` 명령 실행 시 Rulesync 소스 설치/동기화로 인해 기존에 추적 중인
    프로젝션 파일들이 무단 변경되었는지 검출하는 무결성 오라클로 사용된다.

    Returns:
        `git diff` 표준 출력 문자열.

    Raises:
        RuntimeError: git 명령 실패 시.
    """
    result = subprocess.run(
        ["git", "diff", "--no-ext-diff", "--binary"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError("git diff failed while validating generated projections.")
    return result.stdout


def _sync_sources(args: Sequence[str]) -> int:
    """외부 소스를 동기화한 후 프로젝션을 일괄 재생성한다.

    Args:
        args: Rulesync 소스 동기화 플래그 (`install` 또는 `update`).

    Returns:
        종료 코드 (성공 시 0).
    """
    returncode = _run(args)
    if returncode != 0:
        return returncode
    returncode = _run(_ACTIONS["generate"])
    if returncode != 0:
        return returncode
    print(_STALE_PROJECTION_NOTICE, file=sys.stderr)
    return 0


def _validate() -> int:
    """잠긴 프로젝션 상태의 완전 무결성을 검증한다.

    1. 현재 git diff 기준선 확보
    2. frozen install 및 generate 수행 후 git diff 변경 여부(드리프트) 검증
    3. rulesync doctor strict 검사
    4. rulesync generate --check 검사

    Returns:
        모든 검증 통과 시 0, 드리프트 또는 오류 발생 시 1 또는 양수 종료 코드.
    """
    before = _tracked_diff()
    returncode = _sync_sources(_SOURCE_ACTIONS["install"])
    if returncode != 0:
        return returncode
    if _tracked_diff() != before:
        print(
            "Rulesync source installation changed tracked projections; "
            "regenerate and commit them.",
            file=sys.stderr,
        )
        return 1

    returncode = _run(_ACTIONS["doctor"])
    if returncode != 0:
        return returncode
    return _run(_ACTIONS["check"])


def main() -> int:
    parser = argparse.ArgumentParser(
        description=("Run Rulesync using repository rulesync.jsonc and projections."),
    )
    parser.add_argument(
        "action",
        choices=(*_SOURCE_ACTIONS, *_ACTIONS, "validate"),
        help=(
            "refresh project sources, "
            "preview or generate projections, "
            "check drift, run doctor, or validate the locked projection state"
        ),
    )
    args = parser.parse_args()

    try:
        if args.action == "validate":
            return _validate()
        if args.action in _SOURCE_ACTIONS:
            return _sync_sources(_SOURCE_ACTIONS[args.action])

        returncode = _run(_ACTIONS[args.action])
        if returncode != 0:
            return returncode
        if args.action == "generate":
            print(_STALE_PROJECTION_NOTICE, file=sys.stderr)
        return 0
    except RuntimeError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
