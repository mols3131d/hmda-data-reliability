"""한 조사의 턴별 필수 근거를 보존하고 최종 manifest를 확정한다."""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from langfuse.model import ChatPromptClient

from hmda_reliability.reliability_ai import store
from hmda_reliability.reliability_ai.contracts import AgenticReviewInput
from hmda_reliability.reliability_ai.investigation.contracts import (
    InvestigationResult,
    InvestigationTurnRecord,
    ToolCallRecord,
)
from hmda_reliability.reliability_ai.investigation.observations import Observations
from hmda_reliability.reliability_ai.prompt import canonical_json_bytes
from hmda_reliability.reliability_ai.settings import ReliabilityAISettings
from hmda_reliability.runtime_ai.contracts import ChatMessage, ProviderResponse
from hmda_reliability.runtime_ai.provider import (
    ProviderResponseTooLargeError,
    ProviderUnavailableError,
)
from hmda_reliability.runtime_ai.settings import RuntimeAISettings


@dataclass
class InvestigationRun:
    review: AgenticReviewInput
    settings: RuntimeAISettings
    limits: ReliabilityAISettings
    tool_names: set[str]
    dbt_artifact_paths: tuple[Path, Path] | None
    artifact_root: Path
    clock: Callable[[], float]
    deadline: float
    observations: Observations
    invocation_id: str = field(default_factory=lambda: f"inv-{uuid.uuid4().hex}")
    canonical_input: dict[str, object] = field(default_factory=dict)
    prompt: ChatPromptClient | None = None
    compiled_messages: list[list[dict[str, Any]]] = field(default_factory=list)
    message_digests: list[str] = field(default_factory=list)
    turns: list[InvestigationTurnRecord] = field(default_factory=list)
    response_paths: list[Path] = field(default_factory=list)
    tool_records: list[ToolCallRecord] = field(default_factory=list)

    def now(self, point: str) -> float:
        return self.clock()

    def expired(self, point: str) -> bool:
        return self.now(point) >= self.deadline

    @property
    def max_turns(self) -> int:
        return self.limits.max_tool_calls + 2

    def record_prompt(self, messages: tuple[ChatMessage, ...]) -> int:
        compiled = [message.model_dump(mode="json") for message in messages]
        data = canonical_json_bytes(compiled)
        self.message_digests.append("sha256:" + hashlib.sha256(data).hexdigest())
        self.compiled_messages.append(compiled)
        return len(data)

    def record_provider_failure(
        self, turn: int, error: ProviderUnavailableError | ProviderResponseTooLargeError
    ) -> str:
        if isinstance(error, ProviderUnavailableError):
            code = error.failure_code
            usage = metadata = None
        else:
            code = "provider_response_too_large"
            usage = error.usage
            metadata = error.response_metadata
        self.turns.append(
            InvestigationTurnRecord(
                turn=turn,
                role="assistant",
                attempt_count=error.attempt_count,
                latency_ms=error.latency_ms,
                usage=usage,
                response_metadata=metadata,
                failure_code=code,
            )
        )
        return code

    def retain_response(
        self,
        turn: int,
        response: ProviderResponse,
        latency_ms: float,
        failure_code: str | None,
    ) -> None:
        # 뒷 단계에서 쓰기에 실패해도 앞서 회수한 본문과 경로는 남긴다.
        record = InvestigationTurnRecord(
            turn=turn,
            role="assistant",
            content=response.content,
            tool_calls=tuple(
                call.model_dump(mode="json") for call in response.tool_calls
            ),
            raw_tool_calls=response.raw_tool_calls,
            latency_ms=latency_ms,
            attempt_count=response.attempt_count,
            usage=response.usage,
            response_metadata=response.response_metadata,
            failure_code=failure_code,
        )
        self.turns.append(record)
        responses = store.InvocationResponseStore(self.artifact_root)
        key = f"{self.invocation_id}-{turn}"
        self.response_paths.append(
            responses.write(
                key,
                response.content,
                max_response_bytes=self.settings.max_output_bytes,
            )
        )
        if response.tool_calls or response.raw_tool_calls is not None:
            path = store.write_review_json(
                responses.path_for(f"{key}-tool-calls").with_suffix(".json"),
                {
                    "tool_calls": list(record.tool_calls),
                    "raw_tool_calls": response.raw_tool_calls,
                },
                max_record_bytes=self.settings.max_output_bytes * 6 + 128,
            )
            self.turns[-1] = record.model_copy(update={"tool_calls_path": path})

    def record_tool(self, turn: int, record: ToolCallRecord, output: str) -> None:
        self.tool_records.append(record)
        self.turns.append(
            InvestigationTurnRecord(
                turn=turn,
                role="tool",
                tool_call_id=record.call_id,
                content=output,
                latency_ms=record.latency_ms,
            )
        )

    def finish(
        self,
        status: str,
        failure_code: str | None = None,
        *,
        payload: dict[str, Any] | None = None,
    ) -> InvestigationResult:
        path = (
            self.artifact_root
            / "reliability-ai"
            / "investigations"
            / f"{self.invocation_id}.json"
        )
        observation_path = path.with_name(f"{self.invocation_id}-observations.json")
        if status == "completed" and self.expired("before_result"):
            status, failure_code, payload = (
                "budget_exhausted",
                "workflow_budget_exhausted",
                None,
            )

        result = self._result(status, failure_code, payload)
        if result.status == "completed" and self.expired("after_result"):
            result = self._result("budget_exhausted", "workflow_budget_exhausted")
        self.observations.end_child()
        try:
            try:
                result = self._publish(result, path, observation_path)
            except store.InvocationEvidenceDeadlineError:
                # 완료 파일은 저장소에서 회수했다. 만료 사실만 한 번 게시한다.
                result = self._result("budget_exhausted", "workflow_budget_exhausted")
                result = self._publish(result, path, observation_path)
        except (
            store.InvocationEvidenceStoreError,
            ValueError,
            TypeError,
            RecursionError,
        ):
            result = InvestigationResult(
                incident_id=result.incident_id,
                invocation_id=result.invocation_id,
                status="error",
                failure_code="manifest_persistence_failed",
                turns=result.turns,
                response_paths=result.response_paths,
                tool_calls=result.tool_calls,
            )
        self.observations.finish(result, observation_path)
        return result

    def _result(
        self,
        status: str,
        failure_code: str | None,
        payload: dict[str, Any] | None = None,
    ) -> InvestigationResult:
        common = {
            "incident_id": self.review.incident.incident_id,
            "invocation_id": self.invocation_id,
            "tool_calls": tuple(self.tool_records),
            "response_paths": tuple(self.response_paths),
            "turns": tuple(self.turns),
        }
        try:
            result = InvestigationResult.model_validate(
                {
                    **common,
                    "status": status,
                    "failure_code": failure_code,
                    **(payload or {}),
                }
            )
            result.model_dump(mode="json")
            return result
        except (ValueError, RecursionError):
            return InvestigationResult.model_validate(
                {
                    **common,
                    "tool_calls": tuple(
                        _safe_record(record) for record in self.tool_records
                    ),
                    "status": "error",
                    "failure_code": "invalid_investigation_output",
                }
            )

    def _publish(
        self, result: InvestigationResult, path: Path, observation_path: Path
    ) -> InvestigationResult:
        candidate = result.model_copy(update={"manifest_path": path})
        max_bytes = (
            self.limits.max_prompt_bytes + self.settings.max_output_bytes * 4
        ) * (self.max_turns + 1) + 65_536
        store.write_review_json(
            path,
            self._manifest(candidate, observation_path),
            max_record_bytes=max_bytes,
            deadline=self.deadline if candidate.status == "completed" else None,
            clock=self.clock,
        )
        return candidate

    def _manifest(
        self, result: InvestigationResult, observation_path: Path
    ) -> dict[str, object]:
        return {
            "project_revision": self.review.project_revision,
            "input_digest": "sha256:"
            + hashlib.sha256(canonical_json_bytes(self.canonical_input)).hexdigest(),
            "canonical_input": self.canonical_input,
            "evidence_refs": list(self.review.incident.evidence_refs),
            "runtime_configuration": self.settings.sanitized_configuration(),
            "ai_configuration": self.limits.sanitized_configuration(),
            "allowed_tools": sorted(self.tool_names),
            "dbt_artifact_paths": (
                [str(path.resolve()) for path in self.dbt_artifact_paths]
                if self.dbt_artifact_paths is not None
                else None
            ),
            "prompt": (
                {"name": self.prompt.name, "version": self.prompt.version}
                if self.prompt is not None
                else None
            ),
            "compiled_message_digests": self.message_digests,
            "compiled_messages": self.compiled_messages,
            "observation_errors": self.observations.errors,
            "observation_record_path": str(observation_path),
            "trace_id": self.observations.trace_id,
            "result": result.model_dump(mode="json"),
        }


def _safe_record(record: ToolCallRecord) -> ToolCallRecord:
    try:
        record.model_dump(mode="json")
        return record
    except (ValueError, RecursionError):
        return record.model_copy(
            update={
                "arguments": {},
                "result": {
                    "error": "unserializable_tool_record",
                    "raw_evidence": "investigation turns",
                },
                "status": "error",
            }
        )
