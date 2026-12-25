"""각 진입점을 가장 먼저 import해도 동일한 평가 API를 제공한다."""

import subprocess
import sys
from importlib import import_module
from pathlib import Path

import pytest


@pytest.mark.component
@pytest.mark.parametrize(
    "first",
    [
        "data_operations.request",
        "reliability.assessment.detection",
        "reliability",
        "reliability.evaluation",
        "reliability.evaluation.null_spike",
        "incident_evaluation.null_spike",
    ],
)
def test_import_order_and_public_calls(first: str, tmp_path: Path) -> None:
    subprocess.run([sys.executable, __file__, first, str(tmp_path)], check=True)


def _check_imports(first: str, workspace: Path) -> None:
    import_module(f"hmda_reliability.{first}")
    if "evaluation" not in first:
        assert "hmda_reliability.reliability.evaluation" not in sys.modules
        assert "hmda_reliability.incident_evaluation" not in sys.modules

    from hmda_reliability import reliability
    from hmda_reliability.data_operations import DataOperationRequest
    from hmda_reliability.reliability import build_evaluation_report, evaluation

    assert evaluation is reliability.evaluation
    assert set(reliability.__all__) <= set(dir(reliability))
    for name in evaluation.__all__:
        assert name in reliability.__all__
        assert getattr(reliability, name) is getattr(evaluation, name)

    assert build_evaluation_report([]).total_cases == 0
    for kind in ("null_spike", "volume_drop", "freshness_delay", "schema_drift"):
        legacy = import_module(f"hmda_reliability.reliability.evaluation.{kind}")
        runner = import_module(f"hmda_reliability.incident_evaluation.{kind}")
        name = f"evaluate_{kind}_vertical_slice"
        result = (
            "".join(word.title() for word in kind.split("_")) + "VerticalSliceResult"
        )
        for symbol in (name, result):
            assert getattr(legacy, symbol) is getattr(runner, symbol)
            assert getattr(legacy, symbol) is getattr(evaluation, symbol)

        message = "source_file" if kind == "volume_drop" else "observed_at"
        with pytest.raises(ValueError, match=message):
            getattr(legacy, name)(
                request=DataOperationRequest(
                    source_file="missing.csv", database_path=workspace / "target.duckdb"
                ),
                source_paths=(),
                workspace=workspace,
                approve=pytest.fail,
                validate_candidate=pytest.fail,
                validate_target=pytest.fail,
                **({"target_column": "income"} if kind == "null_spike" else {}),
            )
    assert list(workspace.iterdir()) == []


if __name__ == "__main__":
    _check_imports(sys.argv[1], Path(sys.argv[2]))
