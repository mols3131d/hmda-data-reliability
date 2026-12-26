"""도구 기반 단일 에이전트 인시던트 조사 서비스 모듈."""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol

from langfuse import get_client
from langfuse.model import ChatPromptClient
from pydantic import JsonValue, TypeAdapter, ValidationError

from hmda_reliability.reliability_ai.context import ReviewContextTooLargeError
from hmda_reliability.reliability_ai.contracts import AgenticReviewInput
from hmda_reliability.reliability_ai.investigation.contracts import (
    InvestigationResult,
    ToolCallRecord,
)
from hmda_reliability.reliability_ai.investigation.observations import Observations
from hmda_reliability.reliability_ai.investigation.records import InvestigationRun
from hmda_reliability.reliability_ai.investigation.tools import ToolRegistry
from hmda_reliability.reliability_ai.prompt import (
    build_canonical_input,
    canonical_json_bytes,
)
from hmda_reliability.reliability_ai.settings import ReliabilityAISettings
from hmda_reliability.reliability_ai.store import InvocationEvidenceStoreError
from hmda_reliability.runtime_ai.contracts import (
    ChatMessage,
    ProviderResponse,
    ToolCall,
    ToolDefinition,
)
from hmda_reliability.runtime_ai.provider import (
    OpenAICompatibleAdapter,
    ProviderResponseTooLargeError,
    ProviderUnavailableError,
)
from hmda_reliability.runtime_ai.settings import RuntimeAISettings


def investigate_incident(
    review_input: AgenticReviewInput,
    *,
    settings: RuntimeAISettings,
    ai_settings: ReliabilityAISettings | None = None,
    provider: OpenAICompatibleAdapter | None = None,
    tool_registry: ToolRegistry | None = None,
    allowed_tools: tuple[str, ...] | None = None,
    dbt_artifact_paths: tuple[Path, Path] | None = None,
    observe_io: bool = False,
    artifact_root: Path = Path(".local/artifacts"),
    clock: Callable[[], float] = time.monotonic,
) -> InvestigationResult:
    """도구 호출을 동적으로 수행하며 인시던트의 원인, 증거, 불확실성을 조사한다."""
    limits = ai_settings or ReliabilityAISettings()
    adapter = provider or OpenAICompatibleAdapter(settings, clock=clock)
    registry = tool_registry or ToolRegistry.from_review_input(
        review_input,
        allowed_tools=allowed_tools,
        dbt_artifact_paths=dbt_artifact_paths,
    )
    tools = tuple(
        definition
        for definition in registry.definitions
        if allowed_tools is None or definition.function.name in allowed_tools
    )
    tool_names = {definition.function.name for definition in tools}

    observations = Observations(observe_io)
    run = InvestigationRun(
        review=review_input,
        settings=settings,
        limits=limits,
        tool_names=tool_names,
        dbt_artifact_paths=dbt_artifact_paths,
        artifact_root=artifact_root,
        clock=clock,
        deadline=clock() + limits.workflow_budget_seconds,
        observations=observations,
    )
    try:
        run.canonical_input = build_canonical_input(review_input)
    except ReviewContextTooLargeError:
        return run.finish("error", "context_too_large")
    except ValidationError:
        return run.finish("error", "invalid_review_context")
    try:
        client = get_client()
        prompt = client.get_prompt(
            limits.prompt_name,
            type="chat",
            version=limits.prompt_version,
            label=limits.prompt_label if limits.prompt_version is None else None,
            max_retries=0,
            fetch_timeout_seconds=5,
        )
    except Exception:
        return run.finish("error", "prompt_unavailable")
    if not isinstance(prompt, ChatPromptClient) or prompt.is_fallback:
        return run.finish("error", "prompt_unavailable")
    run.prompt = prompt
    observations.start(
        client,
        prompt,
        run.invocation_id,
        review_input.project_revision,
        run.canonical_input,
    )
    return run_investigation(run, prompt, adapter, registry, tools)


class ToolExecutor(Protocol):
    def execute(self, tool_call: ToolCall) -> tuple[ToolCallRecord, str]: ...


def run_investigation(
    run: InvestigationRun,
    prompt: ChatPromptClient,
    adapter: OpenAICompatibleAdapter,
    registry: ToolExecutor,
    tools: tuple[ToolDefinition, ...],
) -> InvestigationResult:
    initial = canonical_json_bytes(run.canonical_input).decode("utf-8")
    history: list[ChatMessage] = []
    executed: set[str] = set()
    observations = run.observations
    for turn in range(run.max_turns):
        if run.expired("before_prompt"):
            return run.finish("budget_exhausted", "workflow_budget_exhausted")
        try:
            messages = tuple(
                ChatMessage.model_validate(message)
                for message in prompt.compile(
                    canonical_input=initial,
                    history=[message.model_dump(mode="json") for message in history],
                )
            )
            size = run.record_prompt(messages)
        except (ValueError, TypeError, RecursionError):
            return run.finish("error", "prompt_unavailable")
        if size > run.limits.max_prompt_bytes:
            return run.finish("error", "prompt_too_large")

        available = tools if len(run.tool_records) < run.limits.max_tool_calls else ()
        turn_start = run.now("turn_start")
        if turn_start >= run.deadline:
            return run.finish("budget_exhausted", "workflow_budget_exhausted")
        observations.start_generation(
            turn,
            run.settings,
            prompt,
            run.compiled_messages[-1],
            run.message_digests[-1],
        )
        remaining = run.deadline - run.now("remaining")
        if remaining <= 0:
            return run.finish("budget_exhausted", "workflow_budget_exhausted")
        try:
            response = adapter.invoke(
                messages,
                output_format="text",
                budget_seconds=remaining,
                tools=available or None,
                tool_choice="auto" if available else "none",
            )
        except (ProviderUnavailableError, ProviderResponseTooLargeError) as error:
            code = run.record_provider_failure(turn, error)
            if isinstance(error, ProviderUnavailableError):
                observations.provider_failure(error)
            return run.finish("error", code)

        latency = max(0.0, (run.now("returned") - turn_start) * 1000)
        failure = _response_failure(response)
        try:
            run.retain_response(turn, response, latency, failure)
        except InvocationEvidenceStoreError:
            return run.finish("error", "response_persistence_failed")
        observations.retained_response(turn, response, failure)
        if run.expired("after_store"):
            return run.finish("budget_exhausted", "workflow_budget_exhausted")
        if failure is not None:
            return run.finish("error", failure)
        if response.response_metadata is not None and (
            response.response_metadata.finish_reason in {"length", "content_filter"}
        ):
            return run.finish("error", "incomplete_provider_response")
        if not response.tool_calls:
            return _final_report(run, response.content)

        history.append(
            ChatMessage(
                role="assistant",
                content=response.content,
                tool_calls=response.tool_calls,
            )
        )
        for call in response.tool_calls:
            if len(run.tool_records) >= run.limits.max_tool_calls:
                return run.finish("budget_exhausted", "tool_call_budget_exhausted")
            if run.expired("before_identity"):
                return run.finish("budget_exhausted", "workflow_budget_exhausted")
            if call.function.name not in run.tool_names:
                return run.finish("error", "tool_not_allowed")
            try:
                arguments, fingerprint = _tool_identity(call)
            except RecursionError:
                return run.finish("error", "invalid_investigation_output")
            if fingerprint in executed:
                return run.finish("tool_cycle_detected", "duplicate_tool_call_cycle")
            executed.add(fingerprint)
            if run.expired("before_tool"):
                return run.finish("budget_exhausted", "workflow_budget_exhausted")
            observations.start_tool(turn, call, arguments)
            if run.expired("dispatch"):
                return run.finish("budget_exhausted", "workflow_budget_exhausted")
            record, output = registry.execute(call)
            observations.tool_result(record)
            run.record_tool(turn, record, output)
            history.append(
                ChatMessage(role="tool", tool_call_id=call.id, content=output)
            )

        if len(run.tool_records) >= run.limits.max_tool_calls:
            history.append(
                ChatMessage(
                    role="user",
                    content=(
                        "도구 호출 한도에 도달했습니다. "
                        "현재까지 확인된 정보로 최종 JSON 보고서를 작성하세요."
                    ),
                )
            )

    return run.finish("budget_exhausted", "max_turns_exceeded")


def _response_failure(response: ProviderResponse) -> str | None:
    if response.raw_tool_calls is not None or (
        response.response_metadata is not None
        and response.response_metadata.content_state == "invalid_tool_calls"
    ):
        return "invalid_provider_tool_calls"
    return None


def _tool_identity(call: ToolCall) -> tuple[object, str]:
    try:
        arguments = json.loads(call.function.arguments or "{}")
        serialized = canonical_json_bytes(arguments).decode("utf-8")
    except ValueError:
        arguments = call.function.arguments
        serialized = arguments.strip()
    return arguments, f"{call.function.name}:{serialized}"


def _final_report(run: InvestigationRun, content: str) -> InvestigationResult:
    try:
        data = _parse_investigation_payload(content)
        TypeAdapter(dict[str, JsonValue]).validate_python(data)
    except (ValueError, RecursionError):
        return run.finish("error", "invalid_investigation_output")
    return run.finish(
        "completed",
        payload={
            "facts": {
                "target_column": run.review.target_column,
                **run.review.deterministic_facts.model_dump(mode="json"),
            },
            **{
                field: data[field]
                for field in ("findings", "hypotheses", "uncertainties")
            },
        },
    )


def _parse_investigation_payload(content: str) -> dict[str, Any]:
    """최종 JSON 객체를 파싱하고 비정형 응답은 거부한다."""
    text = content.strip()
    if text.startswith("```json"):
        text = text[7:]
    if text.startswith("```"):
        text = text[3:]
    if text.endswith("```"):
        text = text[:-3]
    text = text.strip()

    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("investigation output must be a JSON object")
    if any(
        not isinstance(data.get(field), list)
        for field in ("findings", "hypotheses", "uncertainties")
    ):
        raise ValueError("investigation output requires all three report arrays")
    return data
