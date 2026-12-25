"""Tach의 모듈 경계에 더해 루트 재노출과 타입 전용 의존을 검사한다."""

import ast
from collections.abc import Iterator
from importlib.util import resolve_name
from pathlib import Path

import pytest

from hmda_reliability.reliability import evaluation

pytestmark = pytest.mark.component
_ROOT = Path(__file__).resolve().parents[2] / "src" / "hmda_reliability"
_RELIABILITY = "hmda_reliability.reliability"
_RUNNERS = "hmda_reliability.incident_evaluation"
_LEGACY = f"{_RELIABILITY}.evaluation"


def _imports(tree: ast.Module, package: str) -> Iterator[tuple[str, bool]]:
    type_only = {
        child
        for guard in ast.walk(tree)
        if isinstance(guard, ast.If)
        and ast.unparse(guard.test) in {"TYPE_CHECKING", "typing.TYPE_CHECKING"}
        for statement in guard.body
        for child in ast.walk(statement)
    }
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from ((alias.name, node in type_only) for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = resolve_name("." * node.level + (node.module or ""), package)
            for alias in node.names:
                yield f"{base}.{alias.name}", node in type_only


def _forbidden(source: str, imported: str, type_only: bool) -> bool:
    if source == "runtime_ai":
        targets = (_RUNNERS,)
    elif source == "incident_evaluation":
        targets = ("hmda_reliability.reliability_ai", "hmda_reliability.runtime_ai")
    else:
        # 모듈 별칭과 * 대신 필요한 운영 이름을 명시적으로 가져온다.
        if imported in {_RELIABILITY, f"{_RELIABILITY}.*"}:
            return True
        if imported in {f"{_RELIABILITY}.{name}" for name in evaluation.__all__}:
            return True
        targets = (_RUNNERS, _LEGACY)
        if source == "reliability" and not type_only:
            targets += ("hmda_reliability.data_operations",)
    return any(imported == t or imported.startswith(t + ".") for t in targets)


@pytest.mark.parametrize(
    "domain", ["reliability", "data_operations", "incident_evaluation", "runtime_ai"]
)
def test_imports_respect_evaluation_boundary(domain: str) -> None:
    violations = []
    for path in (_ROOT / domain).rglob("*.py"):
        relative = path.relative_to(_ROOT)
        if relative == Path("reliability/__init__.py") or relative.is_relative_to(
            "reliability/evaluation"
        ):
            continue
        package = ".".join((_ROOT.name, *relative.parent.parts))
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for imported, type_only in _imports(tree, package):
            if _forbidden(domain, imported, type_only):
                violations.append(f"{relative} -> {imported}")
    assert violations == []


def test_legacy_modules_only_reexport_evaluation_names() -> None:
    for path in (_ROOT / "reliability/evaluation").rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in tree.body:
            if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
                continue
            if isinstance(node, ast.Assign):
                assert [ast.unparse(target) for target in node.targets] == ["__all__"]
                assert isinstance(ast.literal_eval(node.value), list)
                continue
            assert isinstance(node, ast.ImportFrom), path
            assert (node.module or "").startswith((_RUNNERS + ".", _LEGACY + "."))


@pytest.mark.parametrize(
    "statement",
    [
        "from ... import data_operations",
        "from .. import evaluation as cases",
        "from .. import evaluate_null_spike_vertical_slice",
        "import hmda_reliability.reliability as api",
        "from hmda_reliability.incident_evaluation import null_spike",
    ],
)
def test_hidden_evaluation_dependency_is_rejected(statement: str) -> None:
    tree = ast.parse(f"def detect():\n    {statement}")
    ((imported, type_only),) = _imports(tree, f"{_RELIABILITY}.assessment")
    assert _forbidden("reliability", imported, type_only)


def test_type_guard_does_not_exempt_the_runtime_branch() -> None:
    tree = ast.parse(
        "if TYPE_CHECKING:\n"
        "    from ...data_operations import DbtBuildResult\n"
        "else:\n"
        "    from ...data_operations import run_incident_lifecycle"
    )
    imports = _imports(tree, f"{_RELIABILITY}.assessment")
    assert [_forbidden("reliability", name, flag) for name, flag in imports] == [
        False,
        True,
    ]
