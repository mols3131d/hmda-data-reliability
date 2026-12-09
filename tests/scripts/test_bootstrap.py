"""Repository bootstrap workflow contract tests."""

from __future__ import annotations

import runpy
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from types import FunctionType, ModuleType
from typing import cast

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
BOOTSTRAP_SCRIPT = REPO_ROOT / "scripts" / "bootstrap.py"
Step = tuple[str, Callable[[], int]]


def _load_bootstrap(
    monkeypatch: pytest.MonkeyPatch,
    calls: list[tuple[object, ...]],
    *,
    node_tool_prefix: Path | None = None,
) -> dict[str, object]:
    commands = ModuleType("_commands")

    def fake_run(command: Sequence[str], *, cwd: Path) -> int:
        calls.append(("run", tuple(command), cwd))
        return 0

    def fake_run_npm(args: Sequence[str], *, cwd: Path) -> int:
        calls.append(("run_npm", tuple(args), cwd))
        return 0

    def fake_run_npm_exec(
        package: str,
        binary: str,
        args: Sequence[str],
        *,
        cwd: Path,
    ) -> int:
        calls.append(("run_npm_exec", package, binary, tuple(args), cwd))
        return 0

    def fake_local_node_tool_path(tool: str, *, cwd: Path) -> Path:
        return cwd / ".ci-test-missing-tools" / tool

    commands.__dict__["run"] = fake_run
    commands.__dict__["run_npm"] = fake_run_npm
    commands.__dict__["run_npm_exec"] = fake_run_npm_exec
    commands.__dict__["local_node_tool_path"] = fake_local_node_tool_path
    monkeypatch.setitem(sys.modules, "_commands", commands)
    namespace = runpy.run_path(str(BOOTSTRAP_SCRIPT), run_name="test_bootstrap")
    if node_tool_prefix is not None:
        install_node_tools = cast(FunctionType, namespace["_install_node_tools"])
        install_node_tools.__globals__["NODE_TOOL_PREFIX"] = node_tool_prefix
    return namespace


@pytest.mark.unit
@pytest.mark.parametrize(
    ("action", "expected_labels"),
    [
        (
            "setup",
            ("dependencies", "git hooks", "agent assets", "node tools", "openspec"),
        ),
        ("session", ("dependencies", "agent assets", "node tools")),
        ("update", ("agent assets", "openspec", "node tools")),
    ],
)
def test_bootstrap_action_selects_expected_steps(
    monkeypatch: pytest.MonkeyPatch,
    action: str,
    expected_labels: tuple[str, ...],
) -> None:
    """Each bootstrap action keeps its documented ordered operation set."""
    namespace = _load_bootstrap(monkeypatch, [])

    steps = cast(Callable[[str], list[Step]], namespace["_steps"])
    assert tuple(label for label, _step in steps(action)) == expected_labels


@pytest.mark.unit
@pytest.mark.parametrize("action", ["setup", "session", "update"])
def test_bootstrap_action_executes_expected_commands(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    action: str,
) -> None:
    """Step labels remain bound to the expected external command sequence."""
    calls: list[tuple[object, ...]] = []
    node_prefix = tmp_path / "tooling"
    namespace = _load_bootstrap(
        monkeypatch,
        calls,
        node_tool_prefix=node_prefix,
    )
    shutil_module = namespace["shutil"]
    monkeypatch.setattr(shutil_module, "which", lambda name: "/usr/bin/uv")
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.delenv("CODEX_HOME", raising=False)
    custom_prompt = tmp_path / ".codex" / "prompts" / "opsx-personal.md"
    custom_prompt.parent.mkdir(parents=True)
    custom_prompt.write_text("custom prompt", encoding="utf-8")

    agent_assets = REPO_ROOT / "scripts" / "rulesync.py"
    install_node_tools = (
        "run_npm",
        (
            "install",
            "--prefix",
            str(node_prefix),
            "--no-save",
            "--package-lock=false",
            "@biomejs/biome@2.6.10",
            "tombi@1.12.0",
        ),
        REPO_ROOT,
    )
    sync_openspec = (
        "run_npm_exec",
        "@fission-ai/openspec@2.3.0",
        "openspec",
        ("update",),
        REPO_ROOT,
    )
    setup_openspec = (
        "run_npm_exec",
        "@fission-ai/openspec@2.3.0",
        "openspec",
        ("init", "--tools", "agents", "--scope", "project", "--no-animation"),
        REPO_ROOT,
    )
    sync_dependencies = ("run", ("uv", "sync", "--locked"), REPO_ROOT)
    install_hooks = (
        "run",
        ("uv", "run", "--no-sync", "lefthook", "install"),
        REPO_ROOT,
    )
    expected_calls = {
        "setup": [
            sync_dependencies,
            install_hooks,
            ("run", (sys.executable, str(agent_assets), "install"), REPO_ROOT),
            install_node_tools,
            setup_openspec,
        ],
        "session": [
            sync_dependencies,
            ("run", (sys.executable, str(agent_assets), "install"), REPO_ROOT),
            install_node_tools,
        ],
        "update": [
            ("run", (sys.executable, str(agent_assets), "update"), REPO_ROOT),
            sync_openspec,
            install_node_tools,
        ],
    }

    steps = cast(Callable[[str], list[Step]], namespace["_steps"])
    for _label, step in steps(action):
        assert step() == 0

    assert calls == expected_calls[action]


@pytest.mark.unit
@pytest.mark.parametrize("configured_directory", [False, True])
def test_setup_preserves_legacy_global_openspec_prompts(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    configured_directory: bool,
) -> None:
    prompts = tmp_path / ".codex" / "prompts"
    prompts.mkdir(parents=True)
    legacy_prompt = prompts / "opsx-propose.md"
    legacy_prompt.write_text("existing prompt", encoding="utf-8")
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    if configured_directory:
        monkeypatch.setenv("CODEX_HOME", str(tmp_path / "missing" / ".." / ".codex"))
    else:
        monkeypatch.delenv("CODEX_HOME", raising=False)
    calls: list[tuple[object, ...]] = []
    namespace = _load_bootstrap(monkeypatch, calls)
    setup = cast(Callable[[], int], namespace["_setup_openspec"])

    assert setup() == 0
    assert calls == []
    assert legacy_prompt.read_text(encoding="utf-8") == "existing prompt"
    assert "skipping OpenSpec initialization" in capsys.readouterr().err


@pytest.mark.unit
def test_bootstrap_main_stops_on_the_first_failed_command(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    calls: list[tuple[object, ...]] = []
    namespace = _load_bootstrap(monkeypatch, calls)
    main = cast(FunctionType, namespace["main"])
    monkeypatch.setattr(namespace["shutil"], "which", lambda _name: "/usr/bin/uv")
    monkeypatch.setattr(sys, "argv", [str(BOOTSTRAP_SCRIPT), "setup"])

    def fail_dependencies(command: Sequence[str], *, cwd: Path) -> int:
        calls.append(("run", tuple(command), cwd))
        return 17

    monkeypatch.setitem(main.__globals__, "run", fail_dependencies)

    assert main() == 17
    assert calls == [("run", ("uv", "sync", "--locked"), REPO_ROOT)]
    assert "setup: dependencies failed (exit 17)" in capsys.readouterr().err


@pytest.mark.unit
@pytest.mark.parametrize("failure", [17, FileNotFoundError("missing npm")])
def test_bootstrap_reports_partial_failure_without_running_later_steps(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    failure: int | OSError,
) -> None:
    namespace = _load_bootstrap(monkeypatch, [])
    main = cast(FunctionType, namespace["main"])
    calls: list[str] = []

    def succeeded() -> int:
        calls.append("first")
        return 0

    def failed() -> int:
        calls.append("second")
        if isinstance(failure, OSError):
            raise failure
        return failure

    def not_run() -> int:
        calls.append("third")
        return 0

    monkeypatch.setitem(
        main.__globals__,
        "_steps",
        lambda _action: [("first", succeeded), ("second", failed), ("third", not_run)],
    )
    monkeypatch.setattr(sys, "argv", [str(BOOTSTRAP_SCRIPT), "update"])

    assert main() == (2 if isinstance(failure, OSError) else failure)
    assert calls == ["first", "second"]
    error = capsys.readouterr().err
    assert "update: second" in error
    if isinstance(failure, OSError):
        assert "missing npm" in error
        assert "Traceback" not in error
    else:
        assert "Earlier changes are preserved" in error
