#!/usr/bin/env python3
"""Run a project tool with locked mise versions."""

from __future__ import annotations

import argparse
from pathlib import Path

from _commands import run_mise


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tool")
    parser.add_argument("args", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    return run_mise(args.tool, args.args, cwd=Path(__file__).resolve().parents[1])


if __name__ == "__main__":
    raise SystemExit(main())
