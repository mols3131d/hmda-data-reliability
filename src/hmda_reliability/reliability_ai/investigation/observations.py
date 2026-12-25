"""조사 한 건의 선택적 Langfuse 관측과 오류 기록."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from langfuse.model import ChatPromptClient

from hmda_reliability.reliability_ai import store
from hmda_reliability.reliability_ai.context import project_remote_output
from hmda_reliability.reliability_ai.investigation.contracts import (
    InvestigationResult,
    InvestigationTurnRecord,
    ToolCallRecord,
)
from hmda_reliability.runtime_ai.contracts import ProviderResponse, ToolCall
from hmda_reliability.runtime_ai.provider import ProviderUnavailableError
from hmda_reliability.runtime_ai.settings import RuntimeAISettings


def remote_investigation_output(result: InvestigationResult) -> dict[str, object]:
    """조사와 실험에서 모두 로컬 보존을 확인한 응답만 전송한다."""
    data = result.model_dump(mode="json")
    data["turns"] = [
        payload
        for record, payload in zip(result.turns, data["turns"], strict=True)
        if _can_share(record, len(result.response_paths))
    ]
    return project_remote_output(data)


def _can_share(record: InvestigationTurnRecord, response_count: int) -> bool:
    if record.role != "assistant":
        return True
    if record.tool_calls_path is None and (
        record.tool_calls or record.raw_tool_calls is not None
    ):
        return False
    # 저장 실패 시 해당 턴에서 즉시 종료하므로 응답 경로는 모델 턴 순서와 같다.
    if record.turn < response_count:
        return True
    # 원문이 없는 전송 오류는 메타데이터만 남긴다. 빈 응답도 원문 저장 대상이다.
    return (
        record.failure_code is not None
        and record.failure_code != "invalid_provider_tool_calls"
        and not record.content
    )


class Observations:
    """한 번에 하나의 모델 또는 도구 호출을 루트 아래에서 관측한다."""

    def __init__(self, observe_io: bool) -> None:
        self.observe_io = observe_io
        self.errors: list[str] = []
        self.root: Any = None
        self.child: Any = None
        self.trace_id: str | None = None

    def start(
        self,
        client: Any,
        prompt: ChatPromptClient,
        invocation_id: str,
        revision: str,
        canonical_input: dict[str, object],
    ) -> None:
        try:
            self.root = client.start_observation(
                name="investigate-incident",
                as_type="agent",
                **({"input": canonical_input} if self.observe_io else {}),
                metadata={
                    "invocation_id": invocation_id,
                    "project_revision": revision,
                    "prompt_name": prompt.name,
                    "prompt_version": prompt.version,
                },
            )
            trace_id = self.root.trace_id
            if isinstance(trace_id, str):
                self.trace_id = trace_id
        except Exception:
            self.errors.append("observation_start_failed")

    def start_generation(
        self,
        turn: int,
        settings: RuntimeAISettings,
        prompt: ChatPromptClient,
        messages: list[dict[str, Any]],
        digest: str,
    ) -> None:
        if self.root is None:
            return
        try:
            inputs = {}
            if self.observe_io:
                inputs["input"] = project_remote_output({"messages": messages})[
                    "messages"
                ]
            self.child = self.root.start_observation(
                name="investigate-model",
                as_type="generation",
                model=settings.model,
                prompt=prompt,
                **inputs,
                metadata={"turn": turn, "message_digest": digest},
                model_parameters={
                    "temperature": settings.temperature,
                    "max_tokens": settings.max_output_tokens,
                },
            )
        except Exception:
            self.errors.append("observation_start_failed")

    def provider_failure(self, error: ProviderUnavailableError) -> None:
        self._update(
            self.child,
            level="ERROR",
            status_message=error.failure_code,
            metadata={
                "attempt_count": error.attempt_count,
                "latency_ms": error.latency_ms,
            },
        )

    def retained_response(
        self,
        turn: int,
        response: ProviderResponse,
        failure_code: str | None,
    ) -> None:
        usage = response.usage
        self._update(
            self.child,
            **(
                {"level": "ERROR", "status_message": failure_code}
                if failure_code
                else {}
            ),
            output={
                "role": "assistant",
                "content": response.content,
                "tool_calls": [
                    call.model_dump(mode="json") for call in response.tool_calls
                ],
            },
            usage_details=(
                {
                    key: value
                    for key, value in {
                        "input": usage.prompt_tokens,
                        "output": usage.completion_tokens,
                        "total": usage.total_tokens,
                    }.items()
                    if value is not None
                }
                if usage is not None
                else None
            ),
            metadata={
                "turn": turn,
                "attempt_count": response.attempt_count,
                "latency_ms": response.latency_ms,
            },
        )
        self.end_child()

    def start_tool(self, turn: int, call: ToolCall, arguments: object) -> None:
        if self.root is None:
            return
        try:
            inputs = {}
            if self.observe_io:
                inputs["input"] = project_remote_output({"arguments": arguments})
            self.child = self.root.start_observation(
                name=call.function.name,
                as_type="tool",
                **inputs,
                metadata={"call_id": call.id, "turn": turn},
            )
        except Exception:
            self.errors.append("observation_start_failed")

    def tool_result(self, record: ToolCallRecord) -> None:
        self._update(
            self.child,
            output=record.result,
            metadata={"status": record.status, "latency_ms": record.latency_ms},
        )
        self.end_child()

    def end_child(self) -> None:
        self._end(self.child)
        self.child = None

    def finish(
        self,
        result: InvestigationResult,
        record_path: Path,
    ) -> None:
        self._update(
            self.root,
            output=result,
            metadata={"status": result.status, "failure_code": result.failure_code},
        )
        self._end(self.root)
        try:
            store.write_review_json(
                record_path,
                {"invocation_id": result.invocation_id, "errors": self.errors},
                max_record_bytes=65_536,
            )
        except store.InvocationEvidenceStoreError:
            logging.getLogger(__name__).warning(
                "investigation observation record unavailable",
                extra={"invocation_id": result.invocation_id},
            )

    def _update(
        self,
        observation: Any,
        *,
        output: dict[str, object] | InvestigationResult | None = None,
        **kwargs: Any,
    ) -> None:
        if observation is None:
            return
        try:
            if self.observe_io and output is not None:
                kwargs["output"] = (
                    remote_investigation_output(output)
                    if isinstance(output, InvestigationResult)
                    else project_remote_output(output)
                )
            observation.update(**kwargs)
        except Exception:
            self.errors.append("observation_update_failed")

    def _end(self, observation: Any) -> None:
        if observation is None:
            return
        try:
            observation.end()
        except Exception:
            self.errors.append("observation_end_failed")
