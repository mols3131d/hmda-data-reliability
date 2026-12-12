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
        # All three checks resolve the source tree via Path(__file__).parents[2].
        # In particular, an empty AST input would silently pass after a deeper move.
        path = matches[0]
        if len(path.parts) != 3:
            raise SystemExit(f"Boundary test must stay under tests/<suite>/: {path}")
        paths.append(str(path))
    return paths
