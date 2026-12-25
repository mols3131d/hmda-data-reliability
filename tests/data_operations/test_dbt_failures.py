"""실제 DuckDB·dbt에서 실패 시점별로 후보와 현재 파일 쌍을 대조한다."""

from __future__ import annotations

import fcntl
import json
from pathlib import Path

import duckdb
import pytest

from hmda_reliability.data_operations import (
    DataOperationError,
    DataOperationRequest,
    DbtBuildResult,
    load_raw_data,
    promote_dbt_artifacts,
    run_quality_gated_dbt_build,
)
from hmda_reliability.data_platform.artifacts import ArtifactProjectionLockError
from hmda_reliability.reliability import QualityGateError

pytestmark = pytest.mark.integration

_PREVIOUS = (b"old-manifest", b"old-results")


@pytest.fixture
def loaded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> DataOperationRequest:
    monkeypatch.setenv("DBT_LOG_PATH", str(tmp_path / "logs"))
    source = tmp_path / "raw"
    source.mkdir()
    (source / "year_2025.csv").write_text(
        "activity_year,loan_purpose,action_taken,loan_amount,income,state_code,county_code\n"
        "2025,1,1,100000,80,CA,06001\n",
        encoding="utf-8",
    )
    request = DataOperationRequest(
        database_path=tmp_path / "loans.duckdb",
        source_root=source,
        dbt_run_target_path=tmp_path / "runs",
        dbt_manifest_path=tmp_path / "manifest.json",
        dbt_run_results_path=tmp_path / "run_results.json",
    )
    load_raw_data(request)
    request.dbt_manifest_path.write_bytes(_PREVIOUS[0])
    request.dbt_run_results_path.write_bytes(_PREVIOUS[1])
    return request


def _current(request: DataOperationRequest) -> tuple[bytes, bytes]:
    return (
        request.dbt_manifest_path.read_bytes(),
        request.dbt_run_results_path.read_bytes(),
    )


def _candidate(result: DbtBuildResult) -> tuple[bytes, bytes]:
    return result.manifest_path.read_bytes(), result.run_results_path.read_bytes()


def test_dirty_other_year_blocks_build_without_artifacts(
    loaded: DataOperationRequest,
) -> None:
    with duckdb.connect(loaded.database_path) as connection:
        connection.execute(
            "INSERT INTO raw.hmda_loans SELECT * REPLACE "
            "(2024 AS activity_year, 2024 AS source_year, NULL AS income) "
            "FROM raw.hmda_loans"
        )

    with pytest.raises(QualityGateError, match="source_year=2024") as raised:
        run_quality_gated_dbt_build(loaded)

    assert raised.value.detected_incident_types == ["null_spike(income)"]
    assert not list(loaded.dbt_run_target_path.rglob("*.json"))
    assert _current(loaded) == _PREVIOUS


def test_failed_dbt_source_test_leaves_diagnostics_and_previous_pair(
    loaded: DataOperationRequest,
) -> None:
    with duckdb.connect(loaded.database_path) as connection:
        connection.execute("UPDATE raw.hmda_loans SET source_year = NULL")

    with pytest.raises(DataOperationError) as raised:
        run_quality_gated_dbt_build(loaded)

    assert raised.value.context["return_code"] == 1
    target = Path(raised.value.context["run_target_path"])
    assert target.parent == loaded.dbt_run_target_path
    manifest = json.loads((target / "manifest.json").read_bytes())
    results = json.loads((target / "run_results.json").read_bytes())
    failed = [
        manifest["nodes"][entry["unique_id"]]
        for entry in results["results"]
        if entry["status"] == "fail"
    ]
    assert any(
        node["test_metadata"]["name"] == "not_null"
        and node["column_name"] == "source_year"
        and loaded.asset_name in node["depends_on"]["nodes"]
        for node in failed
    )
    assert _current(loaded) == _PREVIOUS


def test_second_replace_failure_restores_previous_pair_and_allows_retry(
    loaded: DataOperationRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = run_quality_gated_dbt_build(loaded)
    assert result.succeeded and result.return_code == 0
    candidate = _candidate(result)
    assert _current(loaded) == _PREVIOUS
    replace = Path.replace
    failure = OSError("cannot replace run_results")

    def fail_new_results(path: Path, target: Path) -> Path:
        if target == loaded.dbt_run_results_path and path.read_bytes() == candidate[1]:
            assert loaded.dbt_manifest_path.read_bytes() == candidate[0]
            raise failure
        return replace(path, target)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "replace", fail_new_results)
        with pytest.raises(DataOperationError) as raised:
            promote_dbt_artifacts(result, loaded)

    assert raised.value.__cause__ is failure
    assert raised.value.context["run_target_path"] == str(result.manifest_path.parent)
    assert _candidate(result) == candidate
    assert _current(loaded) == _PREVIOUS

    promote_dbt_artifacts(result, loaded)
    assert _current(loaded) == candidate


def test_unlock_failure_reports_error_after_committing_both_files(
    loaded: DataOperationRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = run_quality_gated_dbt_build(loaded)
    candidate = _candidate(result)
    assert _current(loaded) == _PREVIOUS
    flock = fcntl.flock
    failure = OSError("cannot release projection lock")

    def fail_unlock(fd: int, operation: int) -> None:
        if operation == fcntl.LOCK_UN:
            assert _current(loaded) == candidate
            raise failure
        flock(fd, operation)

    monkeypatch.setattr(fcntl, "flock", fail_unlock)
    with pytest.raises(DataOperationError) as raised:
        promote_dbt_artifacts(result, loaded)

    assert isinstance(raised.value.__cause__, ArtifactProjectionLockError)
    assert raised.value.__cause__.__cause__ is failure
    assert raised.value.context["run_target_path"] == str(result.manifest_path.parent)
    assert _candidate(result) == candidate
    assert _current(loaded) == candidate
