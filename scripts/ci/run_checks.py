"""Run one selected CI check in the prepared prospective-merge workspace."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from fnmatch import fnmatchcase
from pathlib import Path

from boundaries import boundary_tests
from changed_files import collect_changed_files, entrypoint, environment_targets, run


def markdown() -> None:
    files = collect_changed_files(patterns=("*.md",))
    if not files:
        return
    run(["biome", "format", "--write", "--no-errors-on-unmatched", "--", *files])
    diff = run(["git", "diff", "--", *files], capture=True)
    if diff:
        print("Markdown formatting suggestions (non-blocking):", flush=True)
        print(diff, end="", flush=True)
        if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
            with Path(summary).open("a", encoding="utf-8") as output:
                output.write(
                    "### Markdown formatting suggestions\n\n"
                    "CI applied formatting changes only in its "
                    "disposable workspace; "
                    "formatting-only drift does not fail this check.\n\n"
                    f"```diff\n{diff}```\n"
                )
    docs = [path for path in files if path.startswith("docs/")]
    if docs:
        run(["biome", "check", "--no-errors-on-unmatched", "--", *docs])


def python() -> None:
    files = collect_changed_files(patterns=("*.py",))
    if files:
        run(["uv", "run", "--no-sync", "ruff", "check", *files])
        run(["uv", "run", "--no-sync", "ruff", "format", "--check", *files])
    type_check = ["uv", "run", "--no-sync", "ty", "check"]
    if os.environ.get("FULL_TYPE", "false") == "true":
        run(type_check)
        return
    targets = [*environment_targets("TYPE_TARGETS"), *files]
    if targets:
        run([*type_check, *targets])


def openspec() -> None:
    validate = ["mise", "exec", "--locked", "--", "openspec", "validate"]
    archived = os.environ.get("ARCHIVED", "false") == "true"
    if os.environ.get("BULK", "false") == "true":
        run([*validate, "--all", "--strict"])
    else:
        specs = environment_targets("SPEC_TARGETS")
        changes = environment_targets("CHANGE_TARGETS")
        if not specs and not changes and not archived:
            print(
                "OpenSpec changed paths were not assigned a validation target",
                file=sys.stderr,
            )
            raise SystemExit(1)
        for target in specs:
            run([*validate, target, "--type", "spec", "--strict"])
        for target in changes:
            run([*validate, target, "--type", "change", "--strict"])
    if archived:
        run([*validate, "--archived"])


_NON_RESOURCE_MARKER_EXPRESSION = "not memory and not stress and not benchmark"


def boundaries() -> None:
    run(
        [
            "uv",
            "run",
            "--no-sync",
            "pytest",
            "-q",
            "-p",
            "no:sugar",
            "--tb=short",
            *boundary_tests(),
        ]
    )


def pytest() -> None:
    common = [
        "uv",
        "run",
        "--no-sync",
        "pytest",
        "-q",
        "-p",
        "no:sugar",
        "--color=no",
        "--tb=short",
        "-ra",
    ]
    full = os.environ.get("FULL_TESTS", "false") == "true"
    targets = [] if full else environment_targets("TARGETS")
    if not full and not targets:
        print("Pytest was not assigned a validation target", file=sys.stderr)
        raise SystemExit(1)
    # A workflow and a script test can select both a suite and its parent.
    directories = set(map(Path, targets))
    targets = [
        target for target in targets if directories.isdisjoint(Path(target).parents)
    ]
    if os.environ.get("BOUNDARIES_CHECKED", "false") == "true":
        common.extend(f"--ignore={path}" for path in boundary_tests())
    if full or len(targets) >= 3:
        common.extend(["-n", "auto"])
    run([*common, "-m", _NON_RESOURCE_MARKER_EXPRESSION, *targets])


def json() -> None:
    files = [
        path
        for path in collect_changed_files(patterns=("*.json", "*.jsonc"))
        if not path.startswith(".mise/locks/")
    ]
    if files:
        run(["python", "scripts/biome.py", "check", *files])


def toml() -> None:
    files = collect_changed_files(patterns=("*.toml",))
    if files:
        run(["python", "scripts/tombi.py", "format", "--check", *files])
        run(["python", "scripts/tombi.py", "lint", *files])


def zizmor() -> None:
    tracked = subprocess.run(
        ["git", "ls-files", "-z"], stdout=subprocess.PIPE, check=True
    ).stdout
    patterns = (
        ".github/workflows/*.yml",
        ".github/workflows/*.yaml",
        "action.yml",
        "action.yaml",
        "*/action.yml",
        "*/action.yaml",
    )
    files = [
        f"./{path}"
        for path in map(os.fsdecode, tracked.split(b"\0"))
        if any(fnmatchcase(path, pattern) for pattern in patterns)
        and Path(path).is_file()
    ]
    if not files:
        print("No tracked GitHub Actions definitions to audit", file=sys.stderr)
        raise SystemExit(1)
    run(
        [
            "zizmor",
            "--offline",
            "--strict-collection",
            "--collect=workflows,actions",
            "--persona=regular",
            "--no-config",
            "--format=github",
            *files,
        ]
    )


def main() -> None:
    checks = {
        "markdown": markdown,
        "python": python,
        "openspec": openspec,
        "pytest": pytest,
        "boundaries": boundaries,
        "json": json,
        "toml": toml,
        "zizmor": zizmor,
    }
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("check", choices=checks)
    args = parser.parse_args()
    checks[args.check]()


if __name__ == "__main__":
    entrypoint(main)
