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
