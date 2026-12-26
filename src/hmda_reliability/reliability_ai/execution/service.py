"""위임된 작업 실행 및 감독자/인간 대상 보고 서비스 모듈."""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import duckdb

from hmda_reliability.reliability.errors import (
    ApprovalGateError,
    BackfillValidationError,
)
from hmda_reliability.reliability.remediation import (
    ApprovedBackfillRequest,
    ApprovedSchemaRecoveryRequest,
    execute_approved_backfill,
)
from hmda_reliability.reliability_ai.contracts import AgenticReviewInput
from hmda_reliability.reliability_ai.execution.contracts import (
    ActionProposal,
    ExecutionReceipt,
    ReportEnvelope,
    TaskEnvelope,
)
from hmda_reliability.reliability_ai.investigation import (
    InvestigationResult,
    investigate_incident,
)
from hmda_reliability.reliability_ai.settings import ReliabilityAISettings
from hmda_reliability.runtime_ai.provider import OpenAICompatibleAdapter
from hmda_reliability.runtime_ai.settings import RuntimeAISettings


def execute_delegated_task(
    task: TaskEnvelope,
    review_input: AgenticReviewInput,
    *,
    settings: RuntimeAISettings,
    ai_settings: ReliabilityAISettings | None = None,
    provider: OpenAICompatibleAdapter | None = None,
    connection: Any | None = None,
    approved_backfill_request: ApprovedBackfillRequest | None = None,
    approved_schema_recovery_request: ApprovedSchemaRecoveryRequest | None = None,
    dbt_artifact_paths: tuple[Path, Path] | None = None,
    artifact_root: Path = Path(".local/artifacts"),
    clock: Callable[[], float] = time.monotonic,
) -> ReportEnvelope:
    """결측 급증을 조사하고 별도 승인된 백필만 실행해 결과를 보고한다.

    스키마 복구 요청이나 대상 충돌은 조사 전에 차단한다. 조사가 완료되어도
    허용된 작업과 외부 승인이 없으면 데이터를 변경하지 않는다.
    """
    conflicts = _request_conflicts(
        task, review_input, approved_backfill_request, approved_schema_recovery_request
    )
    if conflicts:
        return ReportEnvelope(
            report_id=f"rep-{uuid.uuid4().hex}",
            task_id=task.task_id,
            recipient="supervisor" if task.recipient == "supervisor" else "human",
            status="blocked",
            task=task,
            facts=review_input.deterministic_facts.model_dump(mode="json"),
            blocked_or_unknown=tuple(conflicts),
            evidence_refs=tuple(review_input.incident.evidence_refs),
            next_requests=(
                "사건 입력과 일치하는 단일 복구 요청 및 snapshot 참조 필요",
            ),
        )
    configured = ai_settings or ReliabilityAISettings()
    bounded_settings = configured.model_copy(
        update={
            "max_tool_calls": min(configured.max_tool_calls, task.max_tool_calls),
            "workflow_budget_seconds": min(
                configured.workflow_budget_seconds, task.workflow_budget_seconds
            ),
        }
    )
    investigation_result = investigate_incident(
        review_input,
        settings=settings,
        ai_settings=bounded_settings,
        provider=provider,
        allowed_tools=task.allowed_tools,
        dbt_artifact_paths=dbt_artifact_paths,
        artifact_root=artifact_root,
        clock=clock,
    )

    if investigation_result.status != "completed":
        return ReportEnvelope(
            report_id=f"rep-{uuid.uuid4().hex}",
            task_id=task.task_id,
            recipient="supervisor" if task.recipient == "supervisor" else "human",
            status="failed",
            task=task,
            investigation=investigation_result,
            facts=investigation_result.facts,
            hypotheses=investigation_result.hypotheses,
            evidence_refs=tuple(review_input.incident.evidence_refs),
            blocked_or_unknown=(
                "investigation: "
                f"{investigation_result.failure_code or investigation_result.status}",
            ),
            next_requests=("조사 실패 원인 확인 필요",),
        )

    return _execute_and_report(
        task,
        review_input,
        investigation_result,
        connection=connection,
        approved_backfill_request=approved_backfill_request,
    )


def _request_conflicts(
    task: TaskEnvelope,
    review_input: AgenticReviewInput,
    approved_backfill_request: ApprovedBackfillRequest | None,
    approved_schema_recovery_request: ApprovedSchemaRecoveryRequest | None,
) -> list[str]:
    """위임 범위와 대상만 대조한다. 실제 승인과 복구 검증은 복구 API가 맡는다."""
    incident = review_input.incident
    conflicts: list[str] = []
    snapshot_refs = {evidence.evidence_id for evidence in review_input.evidence}
    for evidence in review_input.evidence:
        for key in ("snapshot_id", "baseline_snapshot_id", "current_snapshot_id"):
            reference = evidence.payload.get(key)
            if isinstance(reference, str):
                snapshot_refs.add(reference)
    if not set(task.snapshot_refs).issubset(snapshot_refs):
        conflicts.append("task snapshot_refs conflict with the incident input")
    if approved_schema_recovery_request is not None:
        if approved_backfill_request is not None:
            conflicts.append("only one approved recovery request may be supplied")
        conflicts.append("schema recovery is not supported for null_spike")
        return conflicts

    request = approved_backfill_request
    if request is None:
        return conflicts
    if "execute_approved_backfill" not in task.allowed_actions:
        conflicts.append("execute_approved_backfill is not in task.allowed_actions")
        return conflicts

    # 프로필 요청이 사건의 논리 자산과 복구 대상의 물리 테이블을 연결한다.
    profile = request.profile_request
    if (
        request.approval.incident_id != incident.incident_id
        or profile.asset_name != incident.asset_name
        or profile.table_name != request.table_name
        or str(profile.partition) != incident.partition
        or str(request.source_year) != incident.partition
    ):
        conflicts.append(
            "execute_approved_backfill target conflicts with the incident input"
        )
    # 빈 목록은 전체 열을 측정하는 프로필 요청이다.
    if (
        profile.profile_columns
        and review_input.target_column not in profile.profile_columns
    ):
        conflicts.append("backfill profile excludes the investigated column")
    for proposal in (request.proposal, request.approval.recovery_proposal):
        if proposal is None:
            continue
        if (
            proposal.incident_id != incident.incident_id
            or proposal.incident_type != incident.incident_type
            or proposal.table_name != request.table_name
            or proposal.source_year != request.source_year
            or proposal.source_file != request.source_file
        ):
            conflicts.append("backfill scope conflicts with the incident input")
            break
    return conflicts


def _execute_and_report(
    task: TaskEnvelope,
    review_input: AgenticReviewInput,
    investigation_result: InvestigationResult,
    *,
    connection: Any | None,
    approved_backfill_request: ApprovedBackfillRequest | None,
) -> ReportEnvelope:
    incident = review_input.incident
    receipts: list[ExecutionReceipt] = []
    proposals: list[ActionProposal] = []
    blocked_or_unknown: list[str] = [
        f"{u.topic}: {u.description}" for u in investigation_result.uncertainties
    ]
    report_status = "completed"

    # 승인된 백필 요청이 제공되었고 허용 목록에 포함된 경우
    if approved_backfill_request is not None:
        if "execute_approved_backfill" not in task.allowed_actions:
            blocked_or_unknown.append(
                "execute_approved_backfill is not in task.allowed_actions"
            )
            report_status = "blocked"
        elif connection is None:
            blocked_or_unknown.append(
                "connection is required to execute approved backfill"
            )
            report_status = "blocked"
        else:
            try:
                backfill_result = execute_approved_backfill(
                    connection, approved_backfill_request
                )
                backfill_validated = (
                    backfill_result.validation_passed
                    and backfill_result.freshness_validation_passed is not False
                )
                receipts.append(
                    ExecutionReceipt(
                        receipt_id=f"rec-backfill-{uuid.uuid4().hex[:8]}",
                        task_id=task.task_id,
                        action_type="backfill",
                        executor="reliability.remediation.execute_approved_backfill",
                        approval_id=approved_backfill_request.approval.approval_id,
                        proposal_id=approved_backfill_request.proposal.proposal_id,
                        executed_at=datetime.now(UTC),
                        success=backfill_validated,
                        mutation_state=backfill_result.mutation_state,
                        before_state=str(backfill_result.approved_before_identity),
                        after_state=str(backfill_result.actual_identity),
                        revalidated=backfill_validated,
                        reconciliation_action=backfill_result.reconciliation_action,
                        details=backfill_result.model_dump(mode="json"),
                    )
                )
                if not backfill_validated:
                    report_status = "partial"
                    blocked_or_unknown.append("backfill validation did not pass")
            except BackfillValidationError as exc:
                receipts.append(
                    _failed_backfill_receipt(task, approved_backfill_request, exc)
                )
                blocked_or_unknown.append(f"backfill execution failed: {exc}")
                report_status = _recovery_failure_status(exc.mutation_state)
            except (OSError, duckdb.Error) as exc:
                receipts.append(
                    _failed_backfill_receipt(task, approved_backfill_request, exc)
                )
                blocked_or_unknown.append(f"backfill execution state unknown: {exc}")
                report_status = "failed"
            except ApprovalGateError as exc:
                blocked_or_unknown.append(f"backfill execution failed: {exc}")
                report_status = "blocked"

    # 승인된 복구 실행이 없는 일반 조치 제안 생성 (승인 필요 상태 유지)
    needs_backfill = (
        bool(review_input.draft.backfill_actions)
        or review_input.draft.requires_approval
    )
    if not receipts and report_status == "completed" and needs_backfill:
        proposals.append(
            ActionProposal(
                proposal_id=f"prop-{uuid.uuid4().hex[:8]}",
                task_id=task.task_id,
                action_type="prepare_partition_backfill",
                target_asset=incident.asset_name,
                partition=incident.partition,
                parameters={
                    "recommended_actions": review_input.draft.recommended_actions
                },
                requires_approval=True,
                status="awaiting_approval",
                risk_assessment="데이터 백필은 파티션 검증 및 외부 승인이 필요합니다.",
            )
        )
        report_status = "awaiting_approval"

    recipient_type = "supervisor" if task.recipient == "supervisor" else "human"

    if report_status == "completed":
        next_reqs = tuple(review_input.draft.validation_actions)
    elif report_status == "awaiting_approval":
        next_reqs = ("외부 승인 필요",)
    elif any(receipt.mutation_state == "not_reported" for receipt in receipts):
        next_reqs = ("복구 대상의 실제 상태와 도메인 오류 확인 필요",)
    else:
        next_reqs = ("원인 및 권한 확인 필요",)

    return ReportEnvelope(
        report_id=f"rep-{uuid.uuid4().hex[:8]}",
        task_id=task.task_id,
        recipient=recipient_type,
        status=report_status,
        task=task,
        investigation=investigation_result,
        facts=investigation_result.facts,
        hypotheses=investigation_result.hypotheses,
        proposed_actions=tuple(proposals),
        execution_receipts=tuple(receipts),
        blocked_or_unknown=tuple(blocked_or_unknown),
        evidence_refs=tuple(incident.evidence_refs),
        next_requests=next_reqs,
    )


def _recovery_failure_status(
    mutation_state: str | None,
) -> Literal["failed", "partial"]:
    return (
        "partial"
        if mutation_state
        in {
            "partition_changed",
            "partition_replaced",
            "already_recovered",
            "diverged_after_profile_failure",
        }
        else "failed"
    )


def _failed_backfill_receipt(
    task: TaskEnvelope,
    request: ApprovedBackfillRequest,
    error: BackfillValidationError | OSError | duckdb.Error,
) -> ExecutionReceipt:
    mutation_state = "not_reported"
    reconciliation_action = None
    context: dict[str, Any] = {}
    if isinstance(error, BackfillValidationError):
        mutation_state = error.mutation_state or mutation_state
        reconciliation_action = error.reconciliation_action
        context = error.context
    return ExecutionReceipt(
        receipt_id=f"rec-{uuid.uuid4().hex}",
        task_id=task.task_id,
        action_type="backfill",
        executor="reliability.remediation.execute_approved_backfill",
        approval_id=request.approval.approval_id,
        proposal_id=request.proposal.proposal_id,
        executed_at=datetime.now(UTC),
        success=False,
        mutation_state=mutation_state,
        failure_code=type(error).__name__,
        reconciliation_action=reconciliation_action,
        details={
            "failure_stage": None,
            "context": context,
            "failure_message": str(error),
        },
    )
