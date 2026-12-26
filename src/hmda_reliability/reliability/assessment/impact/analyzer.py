"""공유 잠금으로 보호한 dbt 산출물에서 사고별 계통 영향을 분석한다."""

from collections.abc import Callable, Generator
from contextlib import contextmanager
from functools import partial
from pathlib import Path

from hmda_reliability.data_platform.artifacts import (
    ArtifactProjectionLockError,
    artifact_projection_lock,
)
from hmda_reliability.reliability.assessment.impact.manifest import DbtManifestGraph
from hmda_reliability.reliability.assessment.impact.request import ImpactAnalysisRequest
from hmda_reliability.reliability.assessment.impact.result import ImpactAnalysisResult
from hmda_reliability.reliability.contracts import Incident, LineageEvidence
from hmda_reliability.reliability.errors import ImpactAnalysisError


class DbtImpactAnalyzer:
    """원본 사고를 변경하지 않고 downstream 자산과 계통 근거를 연결한다."""

    def analyze(self, request: ImpactAnalysisRequest) -> ImpactAnalysisResult:
        """단일 사고를 분석하고 잠금 실패를 ImpactAnalysisError로 전달한다."""

        try:
            with self.read_projection(
                request.dbt_manifest_path, request.dbt_run_results_path
            ) as analyze:
                return analyze(request.incident)
        except ArtifactProjectionLockError as exc:
            raise ImpactAnalysisError(str(exc)) from exc

    @contextmanager
    def read_projection(
        self, manifest_path: Path, run_results_path: Path
    ) -> Generator[Callable[[Incident], ImpactAnalysisResult]]:
        """공유 잠금 안에서 하나의 그래프에 묶인 사고별 분석 함수를 제공한다.

        같은 산출물 쌍이 필요한 추가 읽기는 컨텍스트 안에서 수행한다.
        호출자가 진입·종료 시의 ArtifactProjectionLockError를 처리한다.
        """
        with artifact_projection_lock(manifest_path.parent, exclusive=False):
            graph = DbtManifestGraph.from_path(manifest_path)
            if not run_results_path.is_file():
                msg = f"dbt run results를 찾을 수 없습니다: path={run_results_path}"
                raise ImpactAnalysisError(msg)
            yield partial(_analyze_incident, graph, manifest_path, run_results_path)


def _analyze_incident(
    graph: DbtManifestGraph,
    manifest_path: Path,
    run_results_path: Path,
    incident: Incident,
) -> ImpactAnalysisResult:
    downstream_assets = graph.downstream_assets(incident.asset_name)
    lineage_evidence = LineageEvidence(
        lineage_id=_lineage_id(incident.asset_name, incident.partition),
        upstream_asset=incident.asset_name,
        downstream_assets=downstream_assets,
        dbt_manifest_path=str(manifest_path),
        dbt_run_results_path=str(run_results_path),
    )
    return ImpactAnalysisResult(
        incident=incident.model_copy(update={"affected_assets": downstream_assets}),
        lineage_evidence=lineage_evidence,
    )


def analyze_dbt_impact(request: ImpactAnalysisRequest) -> ImpactAnalysisResult:
    """매니페스트 계통 및 기록된 아티팩트 경로로부터 다운스트림 영향을 계산한다."""

    return DbtImpactAnalyzer().analyze(request)


def _lineage_id(asset_name: str, partition: str) -> str:
    normalized_asset = "".join(
        character if character.isalnum() else "_" for character in asset_name.lower()
    ).strip("_")
    return f"lineage_{normalized_asset}_{partition.replace('-', '_')}"
