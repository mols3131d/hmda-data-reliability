"""dbt 후보 파일 쌍의 식별과 배타 잠금 안에서의 현재 파일 교체."""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path

from hmda_reliability.data_operations.errors import DataOperationError
from hmda_reliability.data_platform.artifacts import (
    ArtifactProjectionReadError,
    artifact_projection_id,
)


def verified_projection_id(manifest_path: Path, run_results_path: Path) -> str:
    """빌드 직후와 승격 직전에 두 파일의 존재와 읽기 가능 여부를 확인한다."""
    invalid_paths = [
        path for path in (manifest_path, run_results_path) if not path.is_file()
    ]
    if invalid_paths:
        joined_paths = ", ".join(str(path) for path in invalid_paths)
        msg = f"dbt build artifact를 확인할 수 없습니다: {joined_paths}"
        raise DataOperationError(
            msg,
            context={
                "run_target_path": str(manifest_path.parent),
                "invalid_artifact_paths": [str(path) for path in invalid_paths],
            },
        )

    try:
        return artifact_projection_id(manifest_path, run_results_path)
    except ArtifactProjectionReadError as exc:
        raise DataOperationError(
            "dbt artifact를 읽을 수 없습니다.",
            context={
                "run_target_path": str(manifest_path.parent),
                "artifact_path": str(exc.artifact_path),
            },
        ) from exc


@dataclass(frozen=True)
class _ArtifactPromotion:
    """하나의 candidate artifact를 current projection에 교체하는 경로를 묶는다."""

    source: Path
    destination: Path

    @property
    def staged_path(self) -> Path:
        """Current를 건드리기 전에 준비하는 candidate copy 경로다."""

        return self.destination.with_suffix(f"{self.destination.suffix}.next")

    @property
    def backup_path(self) -> Path:
        """중간 교체 실패 시 current를 복구하는 백업 경로다."""

        return self.destination.with_suffix(f"{self.destination.suffix}.previous")


def replace_current_pair(
    *,
    run_manifest_path: Path,
    run_results_path: Path,
    current_manifest_path: Path,
    current_run_results_path: Path,
) -> None:
    """호출자가 projection 잠금을 보유한 동안 두 파일을 교체한다.

    두 번째 교체까지 성공하면 커밋된다. 그 전의 실패만 복구를 시도한다.
    """
    promotions = (
        _ArtifactPromotion(run_manifest_path, current_manifest_path),
        _ArtifactPromotion(run_results_path, current_run_results_path),
    )
    staged_promotions: list[_ArtifactPromotion] = []
    backed_up_promotions: list[_ArtifactPromotion] = []
    replaced_promotions: list[_ArtifactPromotion] = []
    try:
        # 두 복사본을 모두 준비한 뒤에만 현재 파일을 이동한다.
        for promotion in promotions:
            promotion.destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(promotion.source, promotion.staged_path)
            staged_promotions.append(promotion)

        for promotion in staged_promotions:
            promotion.backup_path.unlink(missing_ok=True)
            if promotion.destination.exists():
                promotion.destination.replace(promotion.backup_path)
                backed_up_promotions.append(promotion)
            promotion.staged_path.replace(promotion.destination)
            replaced_promotions.append(promotion)
    except OSError as exc:
        # 처음 승격할 때는 복원할 백업이 없어도 교체한 파일을 제거해야 한다.
        for promotion in staged_promotions:
            promotion.staged_path.unlink(missing_ok=True)
        for promotion in replaced_promotions:
            promotion.destination.unlink(missing_ok=True)
        for promotion in reversed(backed_up_promotions):
            promotion.backup_path.replace(promotion.destination)
        raise DataOperationError(
            "dbt artifact projection을 승격할 수 없습니다.",
            context={"run_target_path": str(run_manifest_path.parent)},
        ) from exc

    # 커밋 후 백업 정리 실패로 새 파일 쌍을 되돌리지 않는다.
    for promotion in backed_up_promotions:
        try:
            promotion.backup_path.unlink(missing_ok=True)
        except OSError:
            continue
