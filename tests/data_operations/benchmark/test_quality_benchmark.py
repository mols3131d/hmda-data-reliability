"""Opt-in profiling and quality gate workloads on a healthy W0 partition."""

from pathlib import Path

import pytest
from pytest_benchmark.fixture import BenchmarkFixture

from hmda_reliability.data_operations import DataOperationRequest, evaluate_quality_gate
from hmda_reliability.data_platform.duckdb import DuckDBConnectionManager
from hmda_reliability.reliability import (
    FreshnessMeasurementStatus,
    ProfileSnapshot,
    ProfileSnapshotRequest,
    QualityGateError,
    create_profile_snapshot,
)
from tests.data_operations.benchmark.rounds import benchmark_loaded_bronze
from tests.data_operations.benchmark.workload import PreparedWorkload

pytestmark = [pytest.mark.component, pytest.mark.benchmark]


def _profile(request: DataOperationRequest) -> ProfileSnapshot:
    assert request.observed_at is not None
    with DuckDBConnectionManager(request.database_path, read_only=True) as connection:
        return create_profile_snapshot(
            connection,
            ProfileSnapshotRequest(
                asset_name=request.asset_name,
                table_name=request.raw_table_name,
                partition_column=request.partition_column,
                partition=request.source_year,
                profile_columns=request.profile_columns,
                observed_at=request.observed_at,
            ),
        )


def test_benchmark_profile_w0(
    benchmark: BenchmarkFixture, w0_benchmark_workload: PreparedWorkload, tmp_path: Path
) -> None:
    def verify(request: DataOperationRequest, snapshot: ProfileSnapshot) -> None:
        row_count = w0_benchmark_workload.expected.row_count
        assert snapshot.row_count == row_count
        assert snapshot.partition == str(w0_benchmark_workload.spec.source_year)
        assert snapshot.asset_name == request.asset_name
        assert snapshot.observed_at == request.observed_at
        assert snapshot.null_rates == {"income": 0.0, "loan_amount": 0.0}
        assert snapshot.metric_values == {
            "row_count": float(row_count),
            "income.null_count": 0.0,
            "loan_amount.null_count": 0.0,
        }
        assert snapshot.freshness_at is None
        assert snapshot.freshness_status == FreshnessMeasurementStatus.UNAVAILABLE
        with DuckDBConnectionManager(request.database_path) as connection:
            connection.execute(
                "ALTER TABLE raw.hmda_loans ADD COLUMN schema_probe INTEGER"
            )
        assert _profile(request).schema_hash != snapshot.schema_hash

    benchmark_loaded_bronze(
        benchmark,
        w0_benchmark_workload,
        tmp_path,
        scenario="profile",
        run=_profile,
        verify=verify,
    )


def test_benchmark_quality_gate_w0(
    benchmark: BenchmarkFixture, w0_benchmark_workload: PreparedWorkload, tmp_path: Path
) -> None:
    def verify(request: DataOperationRequest, result: None) -> None:
        assert result is None
        # Use the same isolated DB for a negative control after checking Bronze.
        with DuckDBConnectionManager(request.database_path) as connection:
            connection.execute("UPDATE raw.hmda_loans SET loan_amount = NULL")
        with pytest.raises(QualityGateError) as blocked:
            evaluate_quality_gate(request)
        assert blocked.value.detected_incident_types == ["null_spike(loan_amount)"]

    benchmark_loaded_bronze(
        benchmark,
        w0_benchmark_workload,
        tmp_path,
        scenario="quality-gate",
        run=evaluate_quality_gate,
        verify=verify,
    )
