#!/usr/bin/env python3
"""Run the mise-managed Tombi CLI."""

from __future__ import annotations

import sys
from pathlib import Path

from _commands import run_mise

REPO_ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    """Execute repository-local Tombi CLI with all forwarded command-line arguments.

    Returns:
        The exit code of the underlying Tombi command.
    """
    return run_mise("tombi", sys.argv[1:], cwd=REPO_ROOT)


if __name__ == "__main__":
    raise SystemExit(main())
