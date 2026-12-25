"""Python 실행 요청의 환경 변수 적용 범위를 검증한다."""

from pathlib import Path

import pytest

from hmda_reliability.data_operations import (
    data_operation_request_from_environment,
)
from hmda_reliability.data_operations.request import DataOperationRequest


@pytest.mark.unit
def test_request_from_environment_applies_pipeline_overrides() -> None:
    """공개 pipeline environment 설정을 execution request로 변환한다."""

    request = data_operation_request_from_environment(
        {
            "HMDA_RELIABILITY_DUCKDB_PATH": "scratch/test.duckdb",
            "HMDA_RELIABILITY_SOURCE_ROOT": "scratch/hmda",
        }
    )

    assert request.database_path == Path("scratch/test.duckdb")
    assert request.source_root == Path("scratch/hmda")
    assert request.source_year == 2025


@pytest.mark.unit
def test_request_from_environment_preserves_local_defaults() -> None:
    """설정되지 않은 environment는 기존 로컬 실행 기본값을 유지한다."""

    assert data_operation_request_from_environment({}) == DataOperationRequest()


@pytest.mark.unit
@pytest.mark.parametrize("raw_year", ["2024", "next"])
def test_request_from_environment_ignores_source_year_env(raw_year: str) -> None:
    """HMDA_RELIABILITY_SOURCE_YEAR 환경변수는 무시하고 기본값을 유지한다."""

    request = data_operation_request_from_environment(
        {"HMDA_RELIABILITY_SOURCE_YEAR": raw_year}
    )

    assert request.source_year == 2025


@pytest.mark.unit
@pytest.mark.parametrize(
    ("key", "field"),
    [
        ("HMDA_RELIABILITY_DUCKDB_PATH", "database_path"),
        ("HMDA_RELIABILITY_SOURCE_ROOT", "source_root"),
    ],
)
def test_request_from_environment_rejects_empty_paths(key: str, field: str) -> None:
    """빈 pipeline path는 fallback하지 않고 request validation error로 노출한다."""

    with pytest.raises(ValueError, match=field):
        data_operation_request_from_environment({key: ""})
