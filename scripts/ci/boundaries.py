"""Resolve the same dependency checks for execution and subsequent exclusion."""

from pathlib import Path

BOUNDARY_NAMES = (
    "test_tach.py",
    "test_tach_config.py",
    "test_dependency_boundaries.py",
)


def boundary_tests() -> list[str]:
    paths = []
    for name in BOUNDARY_NAMES:
        matches = [path for path in Path("tests").rglob(name) if path.is_file()]
        if len(matches) != 1:
            raise SystemExit(
                f"Expected one boundary test named {name}, found {matches}"
            )
        paths.append(str(matches[0]))
    return paths
