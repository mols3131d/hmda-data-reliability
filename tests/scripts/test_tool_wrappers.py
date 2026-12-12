"""CLI wrapper forwarding contract tests."""

from __future__ import annotations

import runpy
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from types import ModuleType
from typing import cast

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = REPO_ROOT / "scripts"


def _load_script(
    monkeypatch: pytest.MonkeyPatch,
    script_name: str,
    commands_module: ModuleType,
) -> dict[str, object]:
    monkeypatch.setitem(sys.modules, "_commands", commands_module)
    return runpy.run_path(
        str(SCRIPTS_DIR / script_name),
        run_name=f"test_{script_name}",
    )


@pytest.mark.unit
@pytest.mark.parametrize(
    ("script_name", "tool_name"),
    [("biome.py", "biome"), ("tombi.py", "tombi")],
)
def test_mise_wrapper_forwards_tool_and_cli_args(
    monkeypatch: pytest.MonkeyPatch,
    script_name: str,
    tool_name: str,
) -> None:
    """Biome/Tombi wrappers preserve tool identity, argv, and repository cwd."""
    calls: list[tuple[str, tuple[str, ...], Path]] = []
    commands = ModuleType("_commands")

    def fake_run_mise(
        tool: str,
        args: Sequence[str],
        *,
        cwd: Path,
    ) -> int:
        calls.append((tool, tuple(args), cwd))
        return 17

    commands.__dict__["run_mise"] = fake_run_mise
    namespace = _load_script(monkeypatch, script_name, commands)
    monkeypatch.setattr(sys, "argv", [script_name, "check", "example.txt"])

    main = cast(Callable[[], int], namespace["main"])
    assert main() == 17
    assert calls == [(tool_name, ("check", "example.txt"), REPO_ROOT)]


@pytest.mark.unit
def test_rulesync_wrapper_forwards_binary_and_args(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, tuple[str, ...], Path]] = []
    commands = ModuleType("_commands")

    def fake_run_mise(binary: str, args: Sequence[str], *, cwd: Path) -> int:
        calls.append((binary, tuple(args), cwd))
        return 23

    commands.__dict__["run_mise"] = fake_run_mise
    namespace = _load_script(monkeypatch, "rulesync.py", commands)

    run = cast(Callable[[Sequence[str]], int], namespace["_run"])
    assert run(("generate", "--check")) == 23
    assert calls == [("rulesync", ("generate", "--check"), REPO_ROOT)]


@pytest.mark.unit
def test_rulesync_generate_emits_stale_projection_notice(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Rulesync generate prints stale projection review notice to stderr."""
    commands = ModuleType("_commands")
    commands.__dict__["run_mise"] = lambda *_args, **_kwargs: 0
    namespace = _load_script(monkeypatch, "rulesync.py", commands)

    monkeypatch.setattr(sys, "argv", ["rulesync.py", "generate"])

    main = cast(Callable[[], int], namespace["main"])
    assert main() == 0

    captured = capsys.readouterr()
    assert "Rulesync preserves existing projections on generate" in captured.err
    assert "review and prune stale target directories manually" in captured.err
