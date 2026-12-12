"""Git에서 분류한 대상이 실제 pytest에서 소비자와 경계 검사를 한 번씩 실행한다."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.scripts.ci.helpers import (
    CLASSIFIER_SCRIPT,
    commit_change,
    run_step,
)

pytestmark = pytest.mark.component

_PROBE = """
from pathlib import Path
import pytest


@pytest.mark.component
def test_contract():
    with Path("observed").open("a") as log:
        print(Path(__file__).name, file=log)
"""
_CONSUMER = (
    _PROBE
    + """
    for source in (Path("tests/support/inputs.py"), Path("tests/shared/data.py")):
        if source.exists():
            Path("observed-input").write_text(source.read_text())
            break
    else:
        Path("observed-input").write_text("missing")
"""
)
_GUARD = "tests/reliability_ai/test_dependency_boundaries.py"
_SUPPORT = "tests/support/inputs.py"
_OLD = "tests/producer/test_original.py"


@pytest.mark.parametrize(
    "change",
    [
        {_SUPPORT: "VALUE = 2"},
        {_SUPPORT: None},
        {_SUPPORT: None, "tests/shared/data.py": "VALUE = 1"},
        {"tests/producer/conftest.py": "# shared fixture"},
        {_OLD: None},
        {_OLD: None, "tests/consumer/test_renamed.py": _PROBE},
        {_GUARD: None, "tests/architecture/test_dependency_boundaries.py": _PROBE},
    ],
    ids=[
        "support",
        "delete-support",
        "rename-support",
        "fixture",
        "delete",
        "rename",
        "move-guard",
    ],
)
def test_changed_paths_reach_consumers_once(
    repo: Path, change: dict[str, str | None]
) -> None:
    files: dict[str, str | None] = {
        "pytest.ini": "[pytest]\nmarkers =\n    component\n    benchmark\n",
        _SUPPORT: "VALUE = 1",
        _OLD: _PROBE,
        _GUARD: _PROBE,
        "tests/scripts/test_tach.py": _PROBE,
        "tests/scripts/test_tach_config.py": _PROBE,
        "tests/producer/test_remaining.py": _PROBE,
        "tests/consumer/test_consumer.py": _CONSUMER,
        "tests/benchmark/test_inputs.py": _PROBE,
        "tests/benchmark/test_timing.py": _PROBE.replace(
            "@pytest.mark.component", "@pytest.mark.component\n@pytest.mark.benchmark"
        ),
    }
    commit_change(repo, files)
    commit_change(repo, change)
    result = subprocess.run(
        [sys.executable, str(CLASSIFIER_SCRIPT)],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    )
    scope = dict(line.split("=", 1) for line in result.stdout.splitlines())
    assert scope["tests"] == scope["full_tests"] == scope["full_type"] == "true"
    assert (scope["tach"] == "true") == (_GUARD in change)

    # 준비된 가상환경의 pytest로 실행하고 임시 저장소에서 의존성을 다시 설치하지 않는다.
    uv = repo / "uv"
    uv.write_text(
        f"#!{sys.executable}\n"
        "import os, sys\n"
        "assert sys.argv[1:4] == ['run', '--no-sync', 'pytest']\n"
        "os.execv(sys.executable, [sys.executable, '-m', 'pytest', *sys.argv[4:]])\n"
    )
    uv.chmod(0o755)
    env = os.environ | {
        "PATH": f"{repo}{os.pathsep}{os.environ['PATH']}",
        "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
        "PYTEST_PLUGINS": "xdist.plugin",
        "PYTEST_XDIST_AUTO_NUM_WORKERS": "2",
    }
    if scope["tach"] == "true":
        boundary = run_step("boundaries", repo, env)
        assert boundary.returncode == 0, boundary.stdout + boundary.stderr
        assert sorted((repo / "observed").read_text().splitlines()) == [
            "test_dependency_boundaries.py",
            "test_tach.py",
            "test_tach_config.py",
        ]
    selected = run_step(
        "pytest",
        repo,
        env,
        FULL_TESTS=scope["full_tests"],
        TARGETS=scope["targets"],
        BOUNDARIES_CHECKED=scope["tach"],
    )
    assert selected.returncode == 0, selected.stdout + selected.stderr
    current = files | change
    expected_input = (
        current[_SUPPORT] or current.get("tests/shared/data.py") or "missing"
    )
    assert (repo / "observed-input").read_text() == expected_input
    expected = [
        Path(path).name
        for path, content in current.items()
        if content in {_PROBE, _CONSUMER}
    ]
    assert sorted((repo / "observed").read_text().splitlines()) == sorted(expected)
