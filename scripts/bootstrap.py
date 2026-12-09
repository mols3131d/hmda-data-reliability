#!/usr/bin/env python3
"""Bootstrap repository state for setup, sessions, or tooling updates.

Orchestrates initialization and refresh of developer and CI dependencies:
- `setup`: Run once after clone to configure virtualenv dependencies, Git hooks,
  agent assets, local Node tools (Biome, Tombi), and OpenSpec.
- `session`: Fast idempotent restoration of Python dependencies, agent assets,
  and local Node tools needed to start an interactive or CI coding session.
- `update`: Refresh external tooling sources (agent assets, OpenSpec,
  and Node tools in `.local/tooling`).

Failure Semantics:
- Steps execute sequentially in declared order.
- If any step fails (returns non-zero), execution halts immediately and returns
  that exit code.
- If a prerequisite (like `uv`) is missing, raises `RuntimeError` caught by `main`
  and exits with code 2.
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
from collections.abc import Callable
from pathlib import Path

from _commands import local_node_tool_path, run, run_npm, run_npm_exec

REPO_ROOT = Path(__file__).resolve().parents[1]
RULESYNC_SCRIPT = REPO_ROOT / "scripts" / "rulesync.py"
NODE_TOOL_PREFIX = REPO_ROOT / ".local" / "tooling"
NODE_TOOL_PACKAGES = ("@biomejs/biome@2.6.10", "tombi@1.12.0")
NODE_TOOL_NAMES = ("biome", "tombi")
OPENSPEC_PACKAGE = "@fission-ai/openspec@2.3.0"
LEGACY_OPENSPEC_CODEX_WORKFLOWS = (
    "propose",
    "explore",
    "new",
    "continue",
    "apply",
    "update",
    "ff",
    "sync",
    "archive",
    "bulk-archive",
    "verify",
    "onboard",
)

Step = tuple[str, Callable[[], int]]


def _sync_dependencies() -> int:
    """Sync locked Python dependencies via uv.

    Raises:
        RuntimeError: If uv is not available on PATH.
    """
    if shutil.which("uv") is None:
        raise RuntimeError("uv is required to bootstrap this repository.")
    return run(["uv", "sync", "--locked"], cwd=REPO_ROOT)


def _install_hooks() -> int:
    """Install repository Git hooks managed by lefthook."""
    return run(["uv", "run", "--no-sync", "lefthook", "install"], cwd=REPO_ROOT)


def _sync_agent_assets(action: str) -> int:
    """Synchronize agent skills, rules, and prompts via rulesync.py script."""
    return run(
        [sys.executable, str(RULESYNC_SCRIPT), action],
        cwd=REPO_ROOT,
    )


def _sync_openspec() -> int:
    """Update OpenSpec schemas and tooling using npm exec."""
    return run_npm_exec(OPENSPEC_PACKAGE, "openspec", ("update",), cwd=REPO_ROOT)


def _setup_openspec() -> int:
    """Install the shared project skills on a fresh checkout."""
    configured_directory = os.environ.get("CODEX_HOME", "").strip()
    codex_directory = (
        Path(os.path.abspath(REPO_ROOT / configured_directory))
        if configured_directory
        else Path.home() / ".codex"
    )
    # OpenSpec init can automatically migrate legacy global Codex prompts.
    prompts = codex_directory / "prompts"
    if any(
        (prompts / f"opsx-{workflow}.md").is_file()
        for workflow in LEGACY_OPENSPEC_CODEX_WORKFLOWS
    ):
        print(
            "Existing global Codex OpenSpec prompts found. "
            "Leaving them in place and skipping OpenSpec initialization.",
            file=sys.stderr,
        )
        return 0
    return run_npm_exec(
        OPENSPEC_PACKAGE,
        "openspec",
        ("init", "--tools", "agents", "--scope", "project", "--no-animation"),
        cwd=REPO_ROOT,
    )


def _install_node_tools() -> int:
    """Install local Node-based linters and formatters into .local/tooling."""
    NODE_TOOL_PREFIX.mkdir(parents=True, exist_ok=True)
    return run_npm(
        (
            "install",
            "--prefix",
            str(NODE_TOOL_PREFIX),
            "--no-save",
            "--package-lock=false",
            *NODE_TOOL_PACKAGES,
        ),
        cwd=REPO_ROOT,
    )


def _ensure_node_tools() -> int:
    """Ensure required Node tools exist locally, installing only if missing."""
    if all(
        local_node_tool_path(tool, cwd=REPO_ROOT).is_file() for tool in NODE_TOOL_NAMES
    ):
        return 0
    return _install_node_tools()


def _steps(action: str) -> list[Step]:
    """Assemble the ordered sequence of named steps for a given action.

    Args:
        action: One of 'setup', 'session', or 'update'.

    Returns:
        List of (label, step_callable) pairs executed in sequence.
    """
    if action == "update":
        return [
            ("agent assets", lambda: _sync_agent_assets("update")),
            ("openspec", _sync_openspec),
            ("node tools", _install_node_tools),
        ]

    steps: list[Step] = [("dependencies", _sync_dependencies)]
    if action == "setup":
        steps.append(("git hooks", _install_hooks))
    steps.append(("agent assets", lambda: _sync_agent_assets("install")))
    steps.append(("node tools", _ensure_node_tools))
    if action == "setup":
        steps.append(("openspec", _setup_openspec))
    return steps


def main() -> int:
    """CLI entrypoint for repository bootstrapping."""
    parser = argparse.ArgumentParser(
        description="Restore or update repository tooling state."
    )
    parser.add_argument(
        "action",
        choices=("setup", "session", "update"),
        help=(
            "setup once after clone, restore session dependencies and local tools, "
            "or refresh external tooling sources"
        ),
    )
    args = parser.parse_args()

    try:
        for label, step in _steps(args.action):
            print(f"==> {label}", flush=True)
            try:
                returncode = step()
            except (OSError, RuntimeError) as error:
                print(f"error: {args.action}: {label}: {error}", file=sys.stderr)
                return 2
            if returncode != 0:
                print(
                    f"error: {args.action}: {label} failed (exit {returncode}); "
                    "remaining steps were not run. Earlier changes are preserved.",
                    file=sys.stderr,
                )
                return returncode
    except RuntimeError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
