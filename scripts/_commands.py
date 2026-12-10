"""Run repository commands without passing arguments through a shell."""

from __future__ import annotations

import os
import shutil
import subprocess
from collections.abc import Sequence
from pathlib import Path


def run(command: Sequence[str], *, cwd: Path) -> int:
    """Run a command in the specified directory and return its exit code.

    Args:
        command: Command-line elements to execute as an argument vector.
        cwd: Working directory where the subprocess should run.

    Returns:
        The integer return code of the terminated process (non-zero indicates failure).
    """
    return subprocess.run(list(command), cwd=cwd, check=False).returncode


def run_mise_command(args: Sequence[str], *, cwd: Path) -> int:
    """Run mise using the project's configuration and the user's installation cache."""
    mise = shutil.which("mise")
    if mise is None:
        raise RuntimeError("mise is required for repository development tools.")
    empty_config = str(cwd / ".local" / "mise-isolated-config.toml")
    env = os.environ | {
        "MISE_GLOBAL_CONFIG_FILE": empty_config,
        "MISE_SYSTEM_CONFIG_FILE": empty_config,
        "MISE_CEILING_PATHS": str(cwd.parent),
    }
    return subprocess.run([mise, *args], cwd=cwd, env=env, check=False).returncode


def run_mise(tool: str, args: Sequence[str], *, cwd: Path) -> int:
    """Execute the project's locked version of a non-Python tool."""
    if tool == "openspec-strict":
        return run_mise_command(
            [
                "exec",
                "--locked",
                "npm:@fission-ai/openspec@1.12.0",
                "--",
                "openspec",
                "validate",
                *args,
            ],
            cwd=cwd,
        )
    return run_mise_command(["exec", "--locked", "--", tool, *args], cwd=cwd)
