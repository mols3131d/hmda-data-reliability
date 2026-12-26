"""Tests for delegated execution, recovery guards, and reporting."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import NamedTuple
from unittest.mock import MagicMock

import duckdb
import pytest

from hmda_reliability.data_operations import DataOperationRequest
from hmda_reliability.data_platform.duckdb import DuckDBConnectionManager
from hmda_reliability.hmda_data import (
    PartitionContentIdentity,
    load_hmda_loans_partition,
    partition_content_identity,
)
from hmda_reliability.reliability import (
    Approval,
    ApprovalStatus,
    ApprovedBackfillRequest,
    ApprovedSchemaRecoveryRequest,
    BackfillValidationResult,
    DetectionRequest,
    ProfileSnapshotRequest,
    RecoveryProposal,
    RemediationDraftRequest,
    SchemaRecoveryApproval,
    SchemaRecoveryProposal,
    create_profile_snapshot,
    create_remediation_draft,
    create_table_state_identity,
    detect_basic_incidents,
    execute_approved_backfill,
)
from hmda_reliability.reliability.errors import BackfillValidationError
from hmda_reliability.reliability_ai import (
    AgenticReviewInput,
    TaskEnvelope,
    execute_delegated_task,
)
from hmda_reliability.reliability_ai.investigation.contracts import InvestigationResult
from hmda_reliability.runtime_ai.contracts import (
    ChatCompletionRequest,
    ToolCall,
    ToolCallFunction,
    TransportResponse,
)
from hmda_reliability.runtime_ai.provider import (
    OpenAICompatibleAdapter,
    ProviderUnavailableError,
)
from hmda_reliability.runtime_ai.settings import RuntimeAISettings

from .conftest import NullSpikeReviewMaterial


def _settings() -> RuntimeAISettings:
    return RuntimeAISettings(
        base_url="http://localhost:11434/v1",
        api_key="test",
        model="test-model",
        max_retries=0,
    )


class ScriptedTransport:
    def __init__(self, responses: list[TransportResponse]) -> None:
        self.responses = list(responses)
        self.requests: list[ChatCompletionRequest] = []

    def create(self, request: ChatCompletionRequest) -> TransportResponse:
        self.requests.append(request)
        if not self.responses:
            return TransportResponse(
                content='{"findings":[],"hypotheses":[],"uncertainties":[]}'
            )
        return self.responses.pop(0)


def _assert_investigation_artifacts(result: InvestigationResult, root: Path) -> None:
    manifest = result.manifest_path
    assert manifest is not None and manifest.is_relative_to(root)
    record = json.loads(manifest.read_text(encoding="utf-8"))
    assert record["result"]["status"] == result.status
    observations = Path(record["observation_record_path"])
    assert observations.is_relative_to(root) and observations.is_file()
    for response in result.response_paths:
        assert response.is_relative_to(root) and response.is_file()


def _bound_request(
    material: NullSpikeReviewMaterial, *, schema: bool = False
) -> MagicMock:
    incident = material.detection.incident
    request = MagicMock(
        spec=ApprovedSchemaRecoveryRequest if schema else ApprovedBackfillRequest
    )
    request.approval = MagicMock(
        approval_id="schema-approval" if schema else "backfill-approval",
        incident_id=incident.incident_id,
    )
    request.proposal = MagicMock(
        proposal_id="schema-proposal" if schema else "backfill-proposal",
        incident_id=incident.incident_id,
        incident_type=incident.incident_type,
        table_name=incident.asset_name,
        source_year=int(incident.partition),
        source_file=None,
        observation_partition=incident.partition,
    )
    request.approval.recovery_proposal = request.proposal
    request.table_name = incident.asset_name
    request.source_year = int(incident.partition)
    request.source_file = None
    request.profile_request = MagicMock(
        asset_name=incident.asset_name,
        table_name=incident.asset_name,
        partition=incident.partition,
        profile_columns=("income",),
    )
    return request


@pytest.mark.parametrize(
    ("conflict", "value"),
    [
        ("proposal.incident_id", "other-incident"),
        ("proposal.incident_type", "volume_drop"),
        ("approval.incident_id", "other-incident"),
        ("approval.recovery_proposal.table_name", "raw.other"),
        ("profile_request.asset_name", "source.other.raw.hmda_loans"),
        ("proposal.table_name", "raw.other"),
        ("table_name", "raw.other"),
        ("profile_request.table_name", "raw.other"),
        ("proposal.source_year", 2024),
        ("source_year", 2024),
        ("profile_request.partition", "2024"),
        ("source_file", "other.csv"),
        ("both", None),
        ("snapshot", None),
    ],
)
@pytest.mark.unit
def test_delegated_task_rejects_conflicting_inputs_before_investigation(
    null_spike_review_material: NullSpikeReviewMaterial,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    conflict: str,
    value: str | int | None,
) -> None:
    from hmda_reliability.reliability_ai.execution import service

    material = null_spike_review_material
    request = _bound_request(material)
    # 승인 당시 제안과 실행 시 제안 중 한쪽만 바꿔 대조 누락을 검출한다.
    request.approval.recovery_proposal = _bound_request(material).proposal
    if value is not None:
        request.configure_mock(**{conflict: value})
    investigate = MagicMock(side_effect=AssertionError("범위가 충돌해도 조사를 시작함"))
    recover = MagicMock(side_effect=AssertionError("범위가 충돌해도 복구를 시작함"))
    monkeypatch.setattr(service, "investigate_incident", investigate)
    monkeypatch.setattr(service, "execute_approved_backfill", recover)
    report = execute_delegated_task(
        TaskEnvelope(
            task_id="conflict",
            requester="human",
            recipient="human",
            goal="recover",
            allowed_actions=(
                "execute_approved_backfill",
                "execute_approved_schema_recovery",
            ),
            snapshot_refs=("other-snapshot",) if conflict == "snapshot" else (),
        ),
        AgenticReviewInput(
            incident=material.detection.incident,
            evidence=(material.detection.evidence,),
            draft=material.draft,
            project_revision="binding-regression",
        ),
        settings=_settings(),
        connection=object(),
        approved_backfill_request=request,
        approved_schema_recovery_request=(
            _bound_request(material, schema=True) if conflict == "both" else None
        ),
        artifact_root=tmp_path,
    )
    assert report.status == "blocked"
    assert report.investigation is None
    assert report.blocked_or_unknown
    if conflict == "both":
        assert (
            "only one approved recovery request may be supplied"
            in report.blocked_or_unknown
        )
    assert not report.proposed_actions
    assert not report.execution_receipts
    investigate.assert_not_called()
    recover.assert_not_called()


@pytest.mark.integration
@pytest.mark.usefixtures("native_prompt_client")
def test_delegated_task_unapproved_remediation_generates_action_proposal(
    detected_backfill: _DetectedBackfill,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    root = tmp_path / "evidence"
    database, task, review, _ = detected_backfill
    draft = review.draft.model_copy(
        update={
            "backfill_actions": ["prepare_partition_backfill"],
            "requires_approval": True,
        }
    )
    review_input = AgenticReviewInput(
        incident=review.incident,
        evidence=review.evidence,
        draft=draft,
        project_revision=review.project_revision,
    )
    report = execute_delegated_task(
        task.model_copy(update={"allowed_actions": ()}),
        review_input,
        settings=_settings(),
        provider=OpenAICompatibleAdapter(_settings(), transport=ScriptedTransport([])),
        connection=database,
        artifact_root=root,
    )

    assert report.task_id == task.task_id
    assert report.recipient == "human"
    assert report.status == "awaiting_approval"
    (proposal,) = report.proposed_actions
    assert proposal.status == "awaiting_approval"
    assert proposal.requires_approval is True
    assert proposal.action_type == "prepare_partition_backfill"
    assert proposal.target_asset == review.incident.asset_name
    assert proposal.partition == review.incident.partition
    assert report.execution_receipts == ()
    assert report.investigation is not None
    assert len(report.investigation.response_paths) == 1
    _assert_investigation_artifacts(report.investigation, root)
    assert not (tmp_path / ".local" / "artifacts").exists()
    _assert_target_unchanged(detected_backfill)


@pytest.mark.unit
def test_delegated_task_blocks_unauthorized_action(
    null_spike_review_material: NullSpikeReviewMaterial,
    tmp_path: Path,
) -> None:
    material = null_spike_review_material
    review_input = AgenticReviewInput(
        incident=material.detection.incident,
        evidence=(material.detection.evidence,),
        draft=material.draft,
        project_revision="rev-1",
    )

    # allowed_actions에 execute_approved_backfill이 없음
    task = TaskEnvelope(
        task_id="task_2",
        requester="supervisor_agent",
        recipient="supervisor",
        goal="승인되지 않은 백필 시도",
        allowed_actions=(),
    )

    fake_backfill_req = MagicMock(spec=ApprovedBackfillRequest)

    report = execute_delegated_task(
        task,
        review_input,
        settings=_settings(),
        provider=OpenAICompatibleAdapter(_settings(), transport=ScriptedTransport([])),
        approved_backfill_request=fake_backfill_req,
        artifact_root=tmp_path,
    )

    assert report.status == "blocked"
    assert any("allowed_actions" in item for item in report.blocked_or_unknown)
    assert len(report.execution_receipts) == 0


@pytest.mark.parametrize("freshness_validated", [None, True, False])
@pytest.mark.integration
@pytest.mark.usefixtures("native_prompt_client")
def test_delegated_task_preserves_backfill_validation_outcome(
    null_spike_review_material: NullSpikeReviewMaterial,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    freshness_validated: bool | None,
) -> None:
    material = null_spike_review_material
    review_input = AgenticReviewInput(
        incident=material.detection.incident,
        evidence=(material.detection.evidence,),
        draft=material.draft,
        project_revision="rev-1",
    )

    task = TaskEnvelope(
        task_id="task_3",
        requester="supervisor_agent",
        recipient="human",
        goal="승인된 백필 실행",
        allowed_actions=("execute_approved_backfill",),
    )

    # Fake approved request
    mock_request = _bound_request(material)
    mock_request.approval.approval_id = "app_123"
    mock_request.proposal.incident_id = material.detection.incident.incident_id
    mock_request.proposal.proposal_id = "proposal_123"

    # Mock execute_approved_backfill
    fake_val_result = MagicMock(spec=BackfillValidationResult)
    fake_val_result.validation_passed = True
    fake_val_result.freshness_validation_passed = freshness_validated
    fake_val_result.mutation_state = "partition_replaced"
    fake_val_result.reconciliation_action = "overwrite_partition"
    fake_val_result.approved_before_identity = "hash_before"
    fake_val_result.actual_identity = "hash_after"
    fake_val_result.row_count = 100
    fake_val_result.model_dump.return_value = {
        "row_count": 100,
        "freshness_validation_passed": freshness_validated,
        "actual_freshness": {"freshness_status": "unavailable"},
    }

    from hmda_reliability.reliability_ai.execution import service as exec_service

    monkeypatch.setattr(
        exec_service, "execute_approved_backfill", lambda conn, req: fake_val_result
    )

    report = execute_delegated_task(
        task,
        review_input,
        settings=_settings(),
        provider=OpenAICompatibleAdapter(_settings(), transport=ScriptedTransport([])),
        connection=MagicMock(),
        approved_backfill_request=mock_request,
        artifact_root=tmp_path,
    )

    assert report.status == ("partial" if freshness_validated is False else "completed")
    assert len(report.execution_receipts) == 1
    receipt = report.execution_receipts[0]
    assert receipt.action_type == "backfill"
    assert receipt.success is (freshness_validated is not False)
    assert receipt.approval_id == "app_123"
    assert receipt.revalidated is (freshness_validated is not False)
    assert receipt.details["freshness_validation_passed"] is freshness_validated
    assert receipt.details["actual_freshness"] == {"freshness_status": "unavailable"}


@pytest.mark.integration
@pytest.mark.usefixtures("native_prompt_client")
def test_delegated_task_enforces_empty_tool_allowlist_and_timeout(
    null_spike_review_material: NullSpikeReviewMaterial, tmp_path: Path
) -> None:
    material = null_spike_review_material
    transport = ScriptedTransport(
        [
            TransportResponse(
                content="",
                tool_calls=(
                    ToolCall(
                        id="forbidden",
                        function=ToolCallFunction(
                            name="get_incident_evidence",
                            arguments='{"evidence_id":"x"}',
                        ),
                    ),
                ),
            )
        ]
    )
    report = execute_delegated_task(
        TaskEnvelope(
            task_id="restricted",
            requester="human",
            recipient="human",
            goal="read nothing",
            allowed_tools=(),
            workflow_budget_seconds=0.001,
        ),
        AgenticReviewInput(
            incident=material.detection.incident,
            evidence=(material.detection.evidence,),
            draft=material.draft,
            project_revision="limit-regression",
        ),
        settings=_settings(),
        provider=OpenAICompatibleAdapter(_settings(), transport=transport),
        artifact_root=tmp_path,
        clock=lambda: 0.0,
    )
    assert len(transport.requests) == 1
    assert transport.requests[0].tools is None
    assert transport.requests[0].tool_choice == "none"
    assert transport.requests[0].timeout is not None
    assert transport.requests[0].timeout.read <= 0.001
    assert report.status == "failed"
    assert report.investigation is not None
    assert report.investigation.failure_code == "tool_not_allowed"
    assert report.execution_receipts == ()


@pytest.mark.integration
@pytest.mark.usefixtures("native_prompt_client")
def test_provider_failure_is_not_reported_as_completed(
    null_spike_review_material: NullSpikeReviewMaterial,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from hmda_reliability.reliability_ai.execution import service

    monkeypatch.chdir(tmp_path)
    root = tmp_path / "evidence"
    material = null_spike_review_material
    recover = MagicMock()
    monkeypatch.setattr(service, "execute_approved_backfill", recover)
    provider = MagicMock(spec=OpenAICompatibleAdapter)
    provider.invoke.side_effect = ProviderUnavailableError(
        failure_code="provider_connection_error", attempt_count=1, latency_ms=0
    )
    report = execute_delegated_task(
        TaskEnvelope(
            task_id="failed",
            requester="human",
            recipient="human",
            goal="read",
            allowed_actions=("execute_approved_backfill",),
        ),
        AgenticReviewInput(
            incident=material.detection.incident,
            evidence=(material.detection.evidence,),
            draft=material.draft,
            project_revision="failure-regression",
        ),
        settings=_settings(),
        provider=provider,
        artifact_root=root,
        connection=object(),
        approved_backfill_request=_bound_request(material),
    )
    assert report.status == "failed"
    assert report.investigation is not None
    assert report.investigation.failure_code == "provider_connection_error"
    assert report.blocked_or_unknown
    assert not report.execution_receipts
    recover.assert_not_called()
    _assert_investigation_artifacts(report.investigation, root)
    assert not (tmp_path / ".local" / "artifacts").exists()


@pytest.mark.parametrize(
    ("mutation_state", "reconciliation_action", "expected_status"),
    [
        (None, "resume_verification", "failed"),
        ("partition_changed", "resume_verification", "partial"),
        (
            "diverged_after_profile_failure",
            "request_new_validation_and_approval",
            "partial",
        ),
    ],
)
@pytest.mark.integration
@pytest.mark.usefixtures("native_prompt_client")
def test_post_mutation_failure_preserves_reconciliation_evidence(
    null_spike_review_material: NullSpikeReviewMaterial,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mutation_state: str | None,
    reconciliation_action: str,
    expected_status: str,
) -> None:
    from hmda_reliability.reliability_ai.execution import service

    material = null_spike_review_material
    request = _bound_request(material)
    request.approval.approval_id = "approved"
    request.proposal.proposal_id = "proposal"

    def fail_recovery(*args: object) -> None:
        raise BackfillValidationError(
            "verification failed after commit",
            mutation_state=mutation_state,
            reconciliation_action=reconciliation_action,
            context={"actual_identity": {"digest": "after"}},
        )

    monkeypatch.setattr(service, "execute_approved_backfill", fail_recovery)
    report = execute_delegated_task(
        TaskEnvelope(
            task_id="partial",
            requester="human",
            recipient="supervisor",
            goal="recover",
            allowed_actions=("execute_approved_backfill",),
        ),
        AgenticReviewInput(
            incident=material.detection.incident,
            evidence=(material.detection.evidence,),
            draft=material.draft,
            project_revision="failure-regression",
        ),
        settings=_settings(),
        provider=OpenAICompatibleAdapter(_settings(), transport=ScriptedTransport([])),
        connection=object(),
        approved_backfill_request=request,
        artifact_root=tmp_path,
    )
    assert report.status == expected_status
    receipt = report.execution_receipts[0]
    assert receipt.success is False
    assert receipt.revalidated is False
    assert receipt.mutation_state == (mutation_state or "not_reported")
    assert receipt.reconciliation_action == reconciliation_action
    assert receipt.details["context"] == {"actual_identity": {"digest": "after"}}


@pytest.mark.integration
@pytest.mark.usefixtures("native_prompt_client")
def test_backfill_database_error_preserves_unknown_state_and_approval(
    null_spike_review_material: NullSpikeReviewMaterial,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from hmda_reliability.reliability_ai.execution import service

    material = null_spike_review_material
    request = _bound_request(material)

    def fail_recovery(*args: object) -> None:
        raise duckdb.IOException("final identity read failed")

    monkeypatch.setattr(service, "execute_approved_backfill", fail_recovery)
    report = execute_delegated_task(
        TaskEnvelope(
            task_id="backfill-io-failure",
            requester="human",
            recipient="human",
            goal="recover partition",
            allowed_actions=("execute_approved_backfill",),
        ),
        AgenticReviewInput(
            incident=material.detection.incident,
            evidence=(material.detection.evidence,),
            draft=material.draft,
            project_revision="io-failure-regression",
        ),
        settings=_settings(),
        provider=OpenAICompatibleAdapter(_settings(), transport=ScriptedTransport([])),
        connection=object(),
        approved_backfill_request=request,
        artifact_root=tmp_path,
    )
    assert report.status == "failed"
    assert report.investigation is not None
    receipt = report.execution_receipts[0]
    assert receipt.mutation_state == "not_reported"
    assert receipt.approval_id == "backfill-approval"
    assert receipt.proposal_id == "backfill-proposal"
    assert receipt.failure_code == "IOException"
    assert any("실제 상태" in request for request in report.next_requests)


@pytest.fixture
def loan_source(tmp_path: Path) -> Path:
    source = tmp_path / "year_2025.csv"
    source.write_text(
        "activity_year,loan_purpose,action_taken,loan_amount,income,state_code,county_code\n"
        "2025,1,1,100000,120,CA,06001\n",
        encoding="utf-8",
    )
    return source


def _approved_backfill(
    material: NullSpikeReviewMaterial,
    source: Path,
    before: PartitionContentIdentity,
    *,
    approval_id: str,
    profile_request: ProfileSnapshotRequest | None = None,
) -> ApprovedBackfillRequest:
    incident = material.detection.incident
    with DuckDBConnectionManager() as candidate:
        load_hmda_loans_partition(candidate, [source], 2025)
        expected = partition_content_identity(candidate, source_year=2025)
    proposal = RecoveryProposal(
        proposal_id="real-backfill",
        incident_id=incident.incident_id,
        incident_type="null_spike",
        table_name=before.table_name,
        source_year=2025,
        candidate_identity=expected,
        approved_before_identity=before,
        expected_after_identity=expected,
        validation_evidence_refs=("candidate-content", "candidate-dbt"),
        dbt_projection_id="dbt:candidate",
        target_actions=("overwrite_partition", "rerun_profile_snapshot"),
    )
    observed_at = datetime(2026, 11, 7, tzinfo=UTC)
    approval = Approval(
        approval_id=approval_id,
        incident_id=incident.incident_id,
        status=ApprovalStatus.APPROVED,
        requested_by="operator",
        requested_at=observed_at,
        approved_by="data-owner",
        approved_at=observed_at,
        requested_actions=proposal.target_actions,
        recovery_proposal=proposal,
    )
    return ApprovedBackfillRequest(
        approval=approval,
        proposal=proposal,
        table_name=before.table_name,
        source_paths=(source,),
        source_year=2025,
        profile_request=profile_request
        or ProfileSnapshotRequest(
            asset_name=incident.asset_name,
            table_name=before.table_name,
            partition_column="source_year",
            partition=2025,
            profile_columns=("income",),
            observed_at=observed_at,
        ),
    )


def _backfill_task(
    material: NullSpikeReviewMaterial,
) -> tuple[TaskEnvelope, AgenticReviewInput]:
    incident = material.detection.incident
    task = TaskEnvelope(
        task_id="real-domain",
        requester="operator",
        recipient="human",
        goal="recover approved incident",
        allowed_actions=("execute_approved_backfill",),
        snapshot_refs=(material.detection.evidence.evidence_id,),
    )
    review_input = AgenticReviewInput(
        incident=incident,
        evidence=(material.detection.evidence,),
        draft=material.draft,
        project_revision="real-domain-binding",
    )
    return task, review_input


@pytest.mark.integration
@pytest.mark.usefixtures("native_prompt_client")
def test_null_spike_blocks_approved_schema_recovery_before_investigation(
    null_spike_review_material: NullSpikeReviewMaterial,
    tmp_path: Path,
    loan_source: Path,
) -> None:
    task, review = _backfill_task(null_spike_review_material)
    table = "raw.hmda_loans"
    candidate = tmp_path / "candidate.duckdb"
    target = tmp_path / "target.duckdb"
    load_hmda_loans_partition(candidate, [loan_source], 2025)
    load_hmda_loans_partition(target, [loan_source], 2025)
    with DuckDBConnectionManager(candidate, read_only=True) as connection:
        expected = create_table_state_identity(connection, table)
    with DuckDBConnectionManager(target) as connection:
        connection.execute("ALTER TABLE raw.hmda_loans ADD COLUMN extra INTEGER")
        connection.execute("UPDATE raw.hmda_loans SET income = NULL")
        before = create_table_state_identity(connection, table)
    assert before != expected
    proposal = SchemaRecoveryProposal(
        proposal_id="schema-proposal",
        incident_id=review.incident.incident_id,
        observation_partition=review.incident.partition,
        table_name=table,
        candidate_state=expected,
        approved_before_state=before,
        expected_after_state=expected,
        validation_evidence_refs=("candidate-state", "candidate-dbt"),
        dbt_projection_id="dbt:candidate",
        target_actions=("replace_table", "rerun_profile_snapshot"),
    )
    approved_at = datetime(2026, 11, 7, tzinfo=UTC)
    request = ApprovedSchemaRecoveryRequest(
        approval=SchemaRecoveryApproval(
            approval_id="schema-approval",
            incident_id=proposal.incident_id,
            status=ApprovalStatus.APPROVED,
            requested_by="operator",
            requested_at=approved_at,
            approved_by="data-owner",
            approved_at=approved_at,
            requested_actions=proposal.target_actions,
            recovery_proposal=proposal,
        ),
        proposal=proposal,
        target_database_path=target,
        candidate_database_path=candidate,
        profile_request=ProfileSnapshotRequest(
            asset_name=review.incident.asset_name,
            table_name=table,
            partition_column="source_year",
            partition=2025,
            profile_columns=("income",),
            observed_at=approved_at,
        ),
    )
    transport = ScriptedTransport([])
    report = execute_delegated_task(
        task.model_copy(
            update={"allowed_actions": ("execute_approved_schema_recovery",)}
        ),
        review,
        settings=_settings(),
        provider=OpenAICompatibleAdapter(_settings(), transport=transport),
        approved_schema_recovery_request=request,
        artifact_root=tmp_path,
    )

    assert report.status == "blocked"
    assert report.investigation is None
    assert transport.requests == []
    assert report.execution_receipts == ()
    assert report.proposed_actions == ()
    assert any("schema" in reason for reason in report.blocked_or_unknown)
    with DuckDBConnectionManager(target, read_only=True) as connection:
        assert create_table_state_identity(connection, table) == before


class _DetectedBackfill(NamedTuple):
    database: Path
    task: TaskEnvelope
    review: AgenticReviewInput
    request: ApprovedBackfillRequest


@pytest.fixture
def detected_backfill(tmp_path: Path, loan_source: Path) -> _DetectedBackfill:
    operation = DataOperationRequest(
        database_path=tmp_path / "target.duckdb", source_root=tmp_path
    )
    profile = ProfileSnapshotRequest(
        asset_name=operation.asset_name,
        table_name=operation.raw_table_name,
        partition_column=operation.partition_column,
        partition=operation.source_year,
        profile_columns=operation.profile_columns,
        observed_at=datetime(2026, 11, 6, tzinfo=UTC),
    )
    load_hmda_loans_partition(
        operation.database_path,
        [loan_source],
        operation.source_year,
        table_name=operation.raw_table_name,
    )
    with DuckDBConnectionManager(operation.database_path) as connection:
        baseline = create_profile_snapshot(connection, profile)
        connection.execute("UPDATE raw.hmda_loans SET income = NULL")
        current = create_profile_snapshot(connection, profile)
        before = partition_content_identity(
            connection, source_year=operation.source_year
        )
    (detection,) = detect_basic_incidents(
        DetectionRequest(baseline=baseline, current=current)
    )
    draft = create_remediation_draft(
        RemediationDraftRequest(
            incident=detection.incident, evidence=detection.evidence
        )
    )
    material = NullSpikeReviewMaterial(detection=detection, draft=draft)
    task, review = _backfill_task(material)
    request = _approved_backfill(
        material, loan_source, before, approval_id="approved", profile_request=profile
    )
    return _DetectedBackfill(operation.database_path, task, review, request)


def _assert_target_unchanged(case: _DetectedBackfill) -> None:
    with DuckDBConnectionManager(case.database, read_only=True) as connection:
        assert connection.execute("SELECT income FROM raw.hmda_loans").fetchall() == [
            (None,)
        ]
        assert (
            partition_content_identity(connection, source_year=2025)
            == case.request.proposal.approved_before_identity
        )


@pytest.mark.parametrize("conflict", ["asset", "table", "partition", "column"])
@pytest.mark.integration
@pytest.mark.usefixtures("native_prompt_client")
def test_misbound_profile_blocks_investigation_without_changing_target(
    detected_backfill: _DetectedBackfill, tmp_path: Path, conflict: str
) -> None:
    database, task, review, request = detected_backfill
    # 프로필과 요청 자체는 유효하되 탐지 사건 또는 승인 제안과 어긋난다.
    profile = request.profile_request
    if conflict == "asset":
        profile = profile.model_copy(
            update={"asset_name": "source.other.raw.hmda_loans"}
        )
    elif conflict == "table":
        profile = profile.model_copy(update={"table_name": "raw.other"})
    elif conflict == "column":
        profile = profile.model_copy(update={"profile_columns": ("loan_amount",)})
    else:
        profile = profile.model_copy(update={"partition": 2024})
    changed = ApprovedBackfillRequest(
        approval=request.approval,
        proposal=request.proposal,
        source_paths=request.source_paths,
        source_year=2024 if conflict == "partition" else request.source_year,
        table_name=profile.table_name,
        profile_request=profile,
    )
    transport = ScriptedTransport([])
    report = execute_delegated_task(
        task,
        review,
        settings=_settings(),
        provider=OpenAICompatibleAdapter(_settings(), transport=transport),
        connection=database,
        approved_backfill_request=changed,
        artifact_root=tmp_path,
    )

    assert report.status == "blocked"
    assert report.investigation is None
    assert transport.requests == []
    assert report.proposed_actions == ()
    assert report.execution_receipts == ()
    _assert_target_unchanged(detected_backfill)


@pytest.mark.integration
@pytest.mark.usefixtures("native_prompt_client")
def test_standard_draft_completes_without_recovery_authority(
    detected_backfill: _DetectedBackfill, tmp_path: Path
) -> None:
    database, task, review, _ = detected_backfill
    assert review.draft.backfill_actions == []
    assert not review.draft.requires_approval
    report = execute_delegated_task(
        task.model_copy(update={"requires_external_approval": False}),
        review,
        settings=_settings(),
        provider=OpenAICompatibleAdapter(_settings(), transport=ScriptedTransport([])),
        connection=database,
        artifact_root=tmp_path,
    )

    assert report.status == "completed"
    assert report.investigation is not None
    assert report.investigation.status == "completed"
    assert report.proposed_actions == ()
    assert report.execution_receipts == ()
    assert report.next_requests == tuple(review.draft.validation_actions)
    _assert_target_unchanged(detected_backfill)


@pytest.mark.integration
@pytest.mark.usefixtures("native_prompt_client")
def test_rejected_backfill_cannot_be_authorized_by_task(
    detected_backfill: _DetectedBackfill, tmp_path: Path
) -> None:
    database, task, review, request = detected_backfill
    rejected = request.approval.model_copy(
        update={
            "status": ApprovalStatus.REJECTED,
            "approved_by": None,
            "approved_at": None,
            "rejected_by": "data-owner",
            "rejected_at": request.approval.requested_at,
        }
    )
    report = execute_delegated_task(
        task.model_copy(update={"requires_external_approval": False}),
        review,
        settings=_settings(),
        provider=OpenAICompatibleAdapter(_settings(), transport=ScriptedTransport([])),
        connection=database,
        approved_backfill_request=request.model_copy(update={"approval": rejected}),
        artifact_root=tmp_path,
    )

    assert report.status == "blocked"
    assert report.investigation is not None
    assert report.investigation.status == "completed"
    assert any("rejected" in reason for reason in report.blocked_or_unknown)
    assert report.proposed_actions == ()
    assert report.execution_receipts == ()
    _assert_target_unchanged(detected_backfill)


@pytest.mark.parametrize("all_columns", [False, True], ids=["standard", "all_columns"])
@pytest.mark.integration
@pytest.mark.usefixtures("native_prompt_client")
def test_delegated_backfill_recovers_detected_null_spike(
    detected_backfill: _DetectedBackfill, tmp_path: Path, all_columns: bool
) -> None:
    database, task, review, request = detected_backfill
    if all_columns:
        profile = request.profile_request.model_copy(update={"profile_columns": ()})
        request = request.model_copy(update={"profile_request": profile})
    assert review.incident.asset_name == "source.hmda_reliability.raw.hmda_loans"
    assert request.table_name == "raw.hmda_loans"
    assert review.target_column == "income"
    assert review.deterministic_facts.current_null_rate == 1.0
    assert review.draft.backfill_actions == []
    assert not review.draft.requires_approval
    transport = ScriptedTransport([])
    report = execute_delegated_task(
        task,
        review,
        settings=_settings(),
        provider=OpenAICompatibleAdapter(_settings(), transport=transport),
        connection=database,
        approved_backfill_request=request,
        artifact_root=tmp_path,
    )

    assert report.status == "completed", report.blocked_or_unknown
    assert report.investigation is not None
    assert report.investigation.status == "completed"
    assert len(transport.requests) == 1
    assert report.proposed_actions == ()
    (receipt,) = report.execution_receipts
    assert receipt.success and receipt.revalidated
    assert receipt.approval_id == request.approval.approval_id
    assert receipt.proposal_id == request.proposal.proposal_id
    assert receipt.mutation_state == "partition_changed"
    assert receipt.reconciliation_action == "overwrite_partition"
    result = BackfillValidationResult.model_validate(receipt.details)
    assert result.incident_id == review.incident.incident_id
    assert result.validation_passed
    assert result.profile_snapshot.asset_name == review.incident.asset_name
    assert result.profile_snapshot.partition == review.incident.partition
    assert result.profile_snapshot.null_rates["income"] == 0.0
    assert result.approved_before_identity != result.actual_identity
    assert result.actual_identity == request.proposal.candidate_identity
    with DuckDBConnectionManager(database, read_only=True) as connection:
        assert (
            partition_content_identity(connection, source_year=2025)
            == result.actual_identity
        )
        assert connection.execute("SELECT income FROM raw.hmda_loans").fetchall() == [
            (120,)
        ]


@pytest.mark.integration
@pytest.mark.usefixtures("native_prompt_client")
def test_failed_investigation_leaves_backfill_to_an_independent_approval(
    null_spike_review_material: NullSpikeReviewMaterial,
    tmp_path: Path,
    loan_source: Path,
) -> None:
    material = null_spike_review_material
    task, review_input = _backfill_task(material)
    database = tmp_path / "target.duckdb"
    load_hmda_loans_partition(database, [loan_source], 2025)
    with DuckDBConnectionManager(database) as connection:
        connection.execute("UPDATE raw.hmda_loans SET income = NULL")
        before = partition_content_identity(connection, source_year=2025)
        assert connection.execute("SELECT income FROM raw.hmda_loans").fetchall() == [
            (None,)
        ]
        original_rows = connection.execute("SELECT * FROM raw.hmda_loans").fetchall()
    delegated = _approved_backfill(
        material, loan_source, before, approval_id="delegated"
    )
    assert delegated.proposal.candidate_identity != before
    approval_before = delegated.approval.model_dump(mode="json")
    transport = ScriptedTransport([TransportResponse(content="invalid report")])

    def clock() -> float:
        return 0.0

    report = execute_delegated_task(
        task,
        review_input,
        settings=_settings(),
        provider=OpenAICompatibleAdapter(_settings(), transport=transport, clock=clock),
        connection=database,
        approved_backfill_request=delegated,
        artifact_root=tmp_path,
        clock=clock,
    )

    assert report.status == "failed"
    assert report.investigation is not None
    assert report.investigation.failure_code == "invalid_investigation_output"
    assert len(transport.requests) == 1
    _assert_investigation_artifacts(report.investigation, tmp_path)
    assert (
        report.investigation.response_paths[0].read_text(encoding="utf-8")
        == "invalid report"
    )
    assert report.execution_receipts == ()
    assert delegated.approval.model_dump(mode="json") == approval_before
    with DuckDBConnectionManager(database, read_only=True) as connection:
        assert (
            connection.execute("SELECT * FROM raw.hmda_loans").fetchall()
            == original_rows
        )
        assert partition_content_identity(connection, source_year=2025) == before

    independent = _approved_backfill(
        material, loan_source, before, approval_id="independent"
    )
    assert independent.proposal == delegated.proposal
    assert independent.approval.approval_id != delegated.approval.approval_id
    result = execute_approved_backfill(database, independent)

    assert result.approval_id == "independent"
    assert result.incident_id == review_input.incident.incident_id
    assert result.executed_actions == ["overwrite_partition", "rerun_profile_snapshot"]
    assert result.mutation_state == "partition_changed"
    assert result.reconciliation_action == "overwrite_partition"
    assert result.validation_passed
    assert result.profile_snapshot.row_count == 1
    assert result.profile_snapshot.null_rates["income"] == 0.0
    assert result.approved_before_identity == before
    assert result.actual_identity == independent.proposal.candidate_identity
    with DuckDBConnectionManager(database, read_only=True) as connection:
        assert (
            partition_content_identity(connection, source_year=2025)
            == result.actual_identity
        )
        assert connection.execute("SELECT income FROM raw.hmda_loans").fetchall() == [
            (120,)
        ]
    assert len(transport.requests) == 1


@pytest.mark.integration
@pytest.mark.usefixtures("native_prompt_client")
def test_delegated_task_reports_real_backfill_and_domain_approval_block(
    null_spike_review_material: NullSpikeReviewMaterial,
    tmp_path: Path,
    loan_source: Path,
) -> None:
    material = null_spike_review_material
    incident = material.detection.incident
    task, review_input = _backfill_task(material)
    with DuckDBConnectionManager() as connection:
        before = partition_content_identity(connection, source_year=2025)
        request = _approved_backfill(
            material, loan_source, before, approval_id="real-approval"
        )
        approval, proposal = request.approval, request.proposal
        expected = proposal.candidate_identity
        for approved, expected_status in ((False, "blocked"), (True, "completed")):
            active_request = (
                request
                if approved
                else request.model_copy(
                    update={
                        "approval": approval.model_copy(
                            update={"status": ApprovalStatus.PENDING}
                        )
                    }
                )
            )
            report = execute_delegated_task(
                task,
                review_input,
                settings=_settings(),
                provider=OpenAICompatibleAdapter(
                    _settings(), transport=ScriptedTransport([])
                ),
                connection=connection,
                approved_backfill_request=active_request,
                artifact_root=tmp_path,
            )
            assert report.status == expected_status
            assert report.task == task
            assert report.evidence_refs == tuple(incident.evidence_refs)
            actual = partition_content_identity(connection, source_year=2025)
            assert actual == (expected if approved else before)
            if approved:
                assert len(report.execution_receipts) == 1
                receipt = report.execution_receipts[0]
                assert receipt.success and receipt.revalidated
                assert receipt.proposal_id == proposal.proposal_id
                assert receipt.mutation_state == "partition_changed"
                assert receipt.details["actual_identity"] == expected.model_dump(
                    mode="json"
                )
                assert receipt.approval_id == approval.approval_id
            else:
                assert not report.execution_receipts

        connection.close()
        failed = execute_delegated_task(
            task,
            review_input,
            settings=_settings(),
            provider=OpenAICompatibleAdapter(
                _settings(), transport=ScriptedTransport([])
            ),
            connection=connection,
            approved_backfill_request=request,
            artifact_root=tmp_path,
        )
        assert failed.status == "failed"
        assert failed.task == task
        assert failed.evidence_refs == tuple(incident.evidence_refs)
        receipt = failed.execution_receipts[0]
        assert not receipt.success
        assert receipt.mutation_state == "not_reported"
        assert receipt.failure_code == "BackfillValidationError"
        assert receipt.approval_id == approval.approval_id
        assert receipt.proposal_id == proposal.proposal_id
