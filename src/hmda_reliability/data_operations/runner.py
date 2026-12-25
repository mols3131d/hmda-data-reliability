"""Raw load와 dbt build/promotion의 application execution boundary.

dbt build가 생성한 artifact는 run-scoped candidate에 남으며 shared current
artifact projection은 자동으로 바꾸지 않는다. Current projection 변경은 caller가
검증을 마친 뒤 ``promote_dbt_artifacts()``를 명시적으로 호출할 때만 일어난다.
"""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from subprocess import CompletedProcess

from hmda_reliability.data_operations.dbt_artifacts import (
    replace_current_pair,
    verified_projection_id,
)
from hmda_reliability.data_operations.dbt_build import DbtRun, canonical_dbt_directory
from hmda_reliability.data_operations.dbt_result import DbtBuildResult
from hmda_reliability.data_operations.errors import DataOperationError
from hmda_reliability.data_operations.incident_lifecycle import (
    run_incident_lifecycle as run_incident_lifecycle,
)
from hmda_reliability.data_operations.quality_gate import evaluate_quality_gate
from hmda_reliability.data_operations.raw_result import RawLoadResult
from hmda_reliability.data_operations.request import DataOperationRequest
from hmda_reliability.data_platform.artifacts import (
    ArtifactProjectionLockError,
    artifact_projection_lock,
)
from hmda_reliability.data_platform.duckdb import (
    DuckDBMutationLockError,
    database_mutation_lock,
)
from hmda_reliability.hmda_data import discover_hmda_files, load_hmda_loans_partition
from hmda_reliability.logger import get_logger

_LOGGER = get_logger(__name__)


def load_raw_data(request: DataOperationRequest) -> RawLoadResult:
    """원천 파일을 DuckDB raw table로 멱등 적재한다.

    ingestion이 DB 잠금 안에서 원천을 검증하고 연도와 선택한 파일 범위를
    교체한다. 같은 범위를 다시 적재해도 행이 중복되지 않는다.
    """

    hmda_paths = discover_hmda_files(request.source_root)
    hmda_loans_row_count = load_hmda_loans_partition(
        request.database_path,
        hmda_paths,
        request.source_year,
        source_file=request.source_file,
        table_name=request.raw_table_name,
    )
    _LOGGER.info(
        "원천 데이터 적재 완료",
        extra={
            "table_name": request.raw_table_name,
            "source_year": request.source_year,
            "row_count": hmda_loans_row_count,
        },
    )
    return RawLoadResult(
        database_path=request.database_path,
        source_root=request.source_root,
        source_file_count=len(hmda_paths),
        source_year=request.source_year,
        source_file=request.source_file,
        hmda_loans_row_count=hmda_loans_row_count,
    )


def run_dbt_build(request: DataOperationRequest) -> DbtBuildResult:
    """지정한 설정으로 품질 검사 없이 후보를 만든다. 승격은 별도 호출이다."""

    run = DbtRun.prepare(
        database_path=request.database_path,
        target_root=request.dbt_run_target_path,
        project_dir=request.dbt_project_dir,
        profiles_dir=request.dbt_profiles_dir,
    )
    with _dbt_mutation_lock(run):
        process = run.execute()
    return _verified_candidate(run, process)


def run_quality_gated_dbt_build(request: DataOperationRequest) -> DbtBuildResult:
    """전체 Bronze를 재검사하고 같은 DB 잠금 안에서 저장소의 dbt를 실행한다.

    QualityGateError가 발생하면 프로세스를 시작하지 않는다. 성공해도 후보만
    반환하며 현재 파일은 명시적으로 승격할 때까지 유지한다.
    """

    directory = canonical_dbt_directory(
        request.dbt_project_dir, request.dbt_profiles_dir
    )
    run = DbtRun.prepare(
        database_path=request.database_path,
        target_root=request.dbt_run_target_path,
        project_dir=directory,
        profiles_dir=directory,
    )
    with _dbt_mutation_lock(run):
        evaluate_quality_gate(request)
        process = run.execute()
    return _verified_candidate(run, process)


def promote_dbt_artifacts(
    result: DbtBuildResult,
    request: DataOperationRequest,
) -> None:
    """호출자가 검증한 후보를 현재 파일 쌍으로 승격한다.

    잠금 안에서 후보를 재확인한다. 복사 중 후보를 바꾸지 않는 책임은 호출자에게
    있다. 교체 실패 시 이전 쌍 복구를 시도하며, 교체 완료 후 잠금 해제 실패는
    새 파일 쌍을 유지한 채 DataOperationError로 보고한다.
    """

    if not result.succeeded:
        raise DataOperationError("실패한 dbt run artifact는 승격할 수 없습니다.")
    committed = False
    try:
        with artifact_projection_lock(
            request.dbt_manifest_path.parent,
            exclusive=True,
        ):
            projection_id = verified_projection_id(
                result.manifest_path, result.run_results_path
            )
            if projection_id != result.projection_id:
                raise DataOperationError(
                    "dbt artifact projection이 검증 결과와 다릅니다.",
                    context={"run_target_path": str(result.manifest_path.parent)},
                )
            replace_current_pair(
                run_manifest_path=result.manifest_path,
                run_results_path=result.run_results_path,
                current_manifest_path=request.dbt_manifest_path,
                current_run_results_path=request.dbt_run_results_path,
            )
            committed = True
            _LOGGER.info(
                "dbt artifact projection 승격 완료",
                extra={
                    "projection_id": result.projection_id,
                    "manifest_path": str(request.dbt_manifest_path),
                },
            )
    except ArtifactProjectionLockError as exc:
        raise DataOperationError(
            "승격 후 dbt artifact projection lock을 해제할 수 없습니다."
            if committed
            else "dbt artifact projection lock을 획득할 수 없습니다.",
            context={
                "directory": str(request.dbt_manifest_path.parent),
                "run_target_path": str(result.manifest_path.parent),
            },
        ) from exc


@contextmanager
def _dbt_mutation_lock(run: DbtRun) -> Generator[None]:
    process_finished = False
    try:
        with database_mutation_lock(run.database_path):
            yield
            process_finished = True
    except DuckDBMutationLockError as exc:
        raise DataOperationError(
            "dbt 실행 후 target database mutation lock을 해제할 수 없습니다."
            if process_finished
            else "dbt target database mutation lock을 획득할 수 없습니다.",
            context={
                "database_path": str(run.database_path),
                "run_target_path": str(run.target_path),
            },
        ) from exc


def _verified_candidate(run: DbtRun, result: CompletedProcess[str]) -> DbtBuildResult:
    run.check_exit(result)
    manifest_path = run.target_path / "manifest.json"
    run_results_path = run.target_path / "run_results.json"
    projection_id = verified_projection_id(manifest_path, run_results_path)
    _LOGGER.info(
        "dbt build 완료",
        extra={
            "return_code": result.returncode,
            "projection_id": projection_id,
            "run_target_path": str(run.target_path),
        },
    )
    return DbtBuildResult(
        command=run.command,
        return_code=result.returncode,
        manifest_path=manifest_path,
        run_results_path=run_results_path,
        projection_id=projection_id,
        succeeded=True,
    )
