#!/usr/bin/env python3
"""Bootstrap repository state for setup, sessions, or tooling updates.

Orchestrates initialization and refresh of developer and CI dependencies:
- `setup`: Run once after clone to configure virtualenv dependencies, Git hooks,
  agent assets, locked mise tools, and OpenSpec.
- `session`: Fast idempotent restoration of Python dependencies, agent assets,
  and locked mise tools needed to start an interactive or CI coding session.
- `update`: Restore locked mise tools and refresh Rulesync sources and
  OpenSpec integration.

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

from _commands import run, run_mise, run_mise_command

REPO_ROOT = Path(__file__).resolve().parents[1]
RULESYNC_SCRIPT = REPO_ROOT / "scripts" / "rulesync.py"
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
    return run_mise("lefthook", ("install",), cwd=REPO_ROOT)


def _sync_agent_assets(action: str) -> int:
    """Synchronize agent skills, rules, and prompts via rulesync.py script."""
    return run(
        [sys.executable, str(RULESYNC_SCRIPT), action],
        cwd=REPO_ROOT,
    )


def _sync_openspec() -> int:
    """Update OpenSpec schemas and tooling using mise."""
    return run_mise("openspec", ("update",), cwd=REPO_ROOT)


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
    return run_mise(
        "openspec",
        ("init", "--tools", "agents", "--scope", "project", "--no-animation"),
        cwd=REPO_ROOT,
    )


def _install_mise_tools() -> int:
    """Restore non-Python tools from the repository lockfile."""
    return run_mise_command(("install", "--locked"), cwd=REPO_ROOT)


def _steps(action: str) -> list[Step]:
    """Assemble the ordered sequence of named steps for a given action.

    Args:
        action: One of 'setup', 'session', or 'update'.

    Returns:
        List of (label, step_callable) pairs executed in sequence.
    """
    if action == "update":
        return [
            ("mise tools", _install_mise_tools),
            ("agent assets", lambda: _sync_agent_assets("update")),
            ("openspec", _sync_openspec),
        ]

    steps: list[Step] = [
        ("dependencies", _sync_dependencies),
        ("mise tools", _install_mise_tools),
    ]
    if action == "setup":
        steps.append(("git hooks", _install_hooks))
    steps.append(("agent assets", lambda: _sync_agent_assets("install")))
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
