"""합성 결측 급증 한 사례의 조사·전송 판정을 기록하고 격리 재생한다."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal
from uuid import uuid4

from langfuse.api.prompts.types.prompt import Prompt_Chat
from langfuse.model import ChatPromptClient

from hmda_reliability.reliability_ai.contracts import AgenticReviewInput
from hmda_reliability.reliability_ai.investigation import synthetic
from hmda_reliability.reliability_ai.investigation.contracts import (
    InvestigationResult,
    ToolCallRecord,
)
from hmda_reliability.reliability_ai.investigation.journal import (
    Journal,
    JournalError,
    Loaded,
    load_journal,
)
from hmda_reliability.reliability_ai.investigation.observations import Observations
from hmda_reliability.reliability_ai.investigation.records import InvestigationRun
from hmda_reliability.reliability_ai.investigation.service import run_investigation
from hmda_reliability.reliability_ai.investigation.tools import ToolRegistry
from hmda_reliability.reliability_ai.prompt import (
    build_canonical_input,
    canonical_json_bytes,
)
from hmda_reliability.reliability_ai.settings import ReliabilityAISettings
from hmda_reliability.runtime_ai.contracts import (
    ChatCompletionRequest,
    ChatMessage,
    ToolCall,
    ToolDefinition,
    TransportResponse,
)
from hmda_reliability.runtime_ai.provider import (
    OpenAICompatibleAdapter,
    ProviderTransportError,
)
from hmda_reliability.runtime_ai.settings import RuntimeAISettings


@dataclass
class _Capture:
    journal: Journal
    simulation: synthetic.Simulation
    registry: ToolRegistry
    samples: list[dict[str, object]] = field(default_factory=list)

    def sample(self, point: str, turn: int, attempt: int) -> float:
        elapsed = self.simulation.sample(point)
        self.samples.append(
            dict(
                seq=len(self.samples),
                point=point,
                elapsed=elapsed,
                turn=turn,
                attempt=attempt,
            )
        )
        return elapsed

    def gate(self, expired: bool) -> None:
        self.samples[-1]["expired"] = expired

    def event(self, kind: str, data: dict[str, object]) -> None:
        self.journal.append(kind, data)

    def outcome(self, request: ChatCompletionRequest) -> dict[str, object]:
        try:
            response = self.simulation.create(request)
        except ProviderTransportError as exc:
            return {"failure_code": exc.failure_code, "retryable": exc.retryable}
        return {"response": response.model_dump(mode="json")}

    def sleep(self, delay: float) -> None:
        self.simulation.now += delay

    def tool(self, call: ToolCall) -> tuple[ToolCallRecord, str]:
        record, output = self.registry.execute(call)
        provenance = record.result.get("provenance", {})
        if provenance.get("projection_id") != synthetic.PROJECTION_ID:
            raise JournalError("unexpected_projection")
        return record, output


@dataclass
class _Boundaries:
    evidence: _Capture | _Playback
    turn: int = -1
    attempt: int = 0

    def sample(self, point: str) -> float:
        if point == "before_prompt":
            self.turn += 1
            self.attempt = 0
        return self.evidence.sample(point, self.turn, self.attempt)

    def create(self, request: ChatCompletionRequest) -> TransportResponse:
        self.attempt += 1
        self.evidence.event(
            "start",
            {
                "turn": self.turn,
                "attempt": self.attempt,
                "elapsed": self.sample("attempt_start"),
                "request_digest": hashlib.sha256(
                    canonical_json_bytes(request.wire_payload())
                ).hexdigest(),
                "timeout": request.timeout.model_dump() if request.timeout else None,
            },
        )
        outcome = self.evidence.outcome(request)
        self.evidence.event(
            "outcome",
            {
                "turn": self.turn,
                "attempt": self.attempt,
                "elapsed": self.sample("attempt_end"),
                **outcome,
            },
        )
        if "response" in outcome:
            return TransportResponse.model_validate(outcome["response"])
        code, retryable = outcome["failure_code"], outcome["retryable"]
        if not isinstance(code, str) or not isinstance(retryable, bool):
            raise JournalError("corrupt")
        raise ProviderTransportError(failure_code=code, retryable=retryable)

    def sleep(self, delay: float) -> None:
        self.evidence.event(
            "wait",
            {
                "turn": self.turn,
                "attempt": self.attempt,
                "delay": delay,
            },
        )
        self.evidence.sleep(delay)

    def execute(self, tool_call: ToolCall) -> tuple[ToolCallRecord, str]:
        record, output = self.evidence.tool(tool_call)
        self.evidence.event(
            "tool",
            {
                "turn": self.turn,
                "call": tool_call.model_dump(mode="json"),
                "record": record.model_dump(mode="json"),
                "output": output,
            },
        )
        return record, output


@dataclass(kw_only=True)
class _OfflineRun(InvestigationRun):
    boundaries: _Boundaries

    def now(self, point: str) -> float:
        return self.boundaries.sample(point)

    def expired(self, point: str) -> bool:
        expired = super().expired(point)
        self.boundaries.evidence.gate(expired)
        return expired

    def record_prompt(self, messages: tuple[ChatMessage, ...]) -> int:
        size = super().record_prompt(messages)
        self.boundaries.evidence.event(
            "prompt",
            {
                "turn": self.boundaries.turn,
                "messages": self.compiled_messages[-1],
                "digest": self.message_digests[-1],
            },
        )
        return size


def _run(
    invocation_id: str,
    review: AgenticReviewInput,
    tools: tuple[ToolDefinition, ...],
    evidence: _Capture | _Playback,
) -> InvestigationResult:
    limits = ReliabilityAISettings(max_tool_calls=2, workflow_budget_seconds=10)
    settings = RuntimeAISettings(
        base_url="https://offline.invalid",
        api_key="unused",
        model="synthetic",
        max_retries=1,
    )
    prompt = ChatPromptClient(
        Prompt_Chat(
            name="synthetic/null-spike",
            version=1,
            config={},
            labels=[],
            tags=[],
            prompt=[
                {"role": "user", "content": "{{canonical_input}}"},
                {"type": "placeholder", "name": "history"},
            ],
        )
    )
    evidence.event(
        "input",
        {
            "case": "null-spike-zero-baseline@v1",
            "review": review.model_dump(mode="json"),
            "tools": [tool.model_dump(mode="json") for tool in tools],
            "limits": limits.sanitized_configuration(),
            "runtime": settings.model_dump(
                mode="json", exclude={"base_url", "api_key"}
            ),
            "prompt": {
                "name": prompt.name,
                "version": prompt.version,
                "template": prompt.prompt,
            },
        },
    )
    boundaries = _Boundaries(evidence)
    adapter = OpenAICompatibleAdapter(
        settings,
        transport=boundaries,
        sleep=boundaries.sleep,
        clock=lambda: boundaries.sample("provider"),
    )
    deadline = boundaries.sample("origin") + limits.workflow_budget_seconds

    def publication_clock() -> float:
        elapsed = boundaries.sample("publish")
        evidence.gate(elapsed >= deadline)
        return elapsed

    with TemporaryDirectory() as temp:
        run = _OfflineRun(
            boundaries=boundaries,
            review=review,
            settings=settings,
            limits=limits,
            tool_names={tool.function.name for tool in tools},
            dbt_artifact_paths=None,
            artifact_root=Path(temp),
            clock=publication_clock,
            deadline=deadline,
            observations=Observations(False),
            invocation_id=invocation_id,
            canonical_input=build_canonical_input(review),
            prompt=prompt,
        )
        result = run_investigation(run, prompt, adapter, boundaries, tools)
        if result.failure_code in {
            "response_persistence_failed",
            "manifest_persistence_failed",
        }:
            raise _StorageFailure(result.failure_code)
        # 임시 파일 경로는 비교하거나 외부에 전달하지 않는다.
        return result.model_copy(
            update={
                "response_paths": (),
                "manifest_path": None,
                "turns": tuple(
                    turn.model_copy(update={"tool_calls_path": None})
                    for turn in result.turns
                ),
            }
        )


def record_null_spike(
    directory: Path,
    *,
    revision: str,
    pair: tuple[Path, Path],
    scenario: synthetic.Scenario,
) -> Path:
    """새 디렉터리에 합성 시도와 결과를 보존한다. 실패 시 기존 근거를 유지한다."""
    if not isinstance(scenario, synthetic.Scenario):
        raise ValueError("expected a synthetic scenario")
    review = synthetic.null_spike(revision)
    registry = synthetic.synthetic_registry(review, pair)
    journal = Journal(directory)
    capture = _Capture(journal, synthetic.Simulation(scenario), registry)
    try:
        result = _run(journal.invocation_id, review, registry.definitions, capture)
    except OSError as error:
        raise JournalError("write_failed") from error
    return journal.seal(result, capture.samples)


@dataclass(frozen=True)
class Replay:
    status: Literal["replayed", "diverged", "unreplayable"]
    reason: str | None = None
    result: InvestigationResult | None = None
    source_digest: str | None = None
    replay_id: str = field(default_factory=lambda: uuid4().hex)


class _StorageFailure(JournalError):
    """재생과 기록이 공유하는 임시 조사 저장소에 쓰지 못했다."""


class _Difference(Exception):
    """호환되는 원자료와 실제 제어 흐름 사이의 최초 차이."""


@dataclass
class _Playback:
    source: Loaded
    expected: Loaded
    event_index: int = 0
    sample_index: int = 0

    def sample(self, point: str, turn: int, attempt: int) -> float:
        if self.sample_index >= len(self.source.samples):
            raise JournalError("missing")
        sample = self.source.samples[self.sample_index]
        if (sample["point"], sample["turn"], sample["attempt"]) != (
            point,
            turn,
            attempt,
        ):
            raise JournalError("out_of_order")
        if self.sample_index >= len(self.expected.samples):
            raise _Difference(point)
        reference = self.expected.samples[self.sample_index]
        if (reference["point"], reference["turn"], reference["attempt"]) != (
            point,
            turn,
            attempt,
        ):
            raise _Difference(point)
        self.sample_index += 1
        elapsed = sample["elapsed"]
        if not isinstance(elapsed, (float, int)):
            raise JournalError("corrupt")
        return elapsed

    def gate(self, expired: bool) -> None:
        index = self.sample_index - 1
        point = self.source.samples[index]["point"]
        if self.expected.samples[index]["expired"] is not expired:
            raise _Difference(point)

    def _next(self, kind: str) -> dict[str, object]:
        if self.event_index >= len(self.source.events):
            raise JournalError("missing")
        actual, data = self.source.events[self.event_index]
        if actual != kind:
            raise _Difference(kind)
        return data

    def event(self, kind: str, data: dict[str, object]) -> None:
        if self._next(kind) != data or self.event_index >= len(self.expected.events):
            raise _Difference(kind)
        if self.expected.events[self.event_index] != (kind, data):
            raise _Difference(kind)
        self.event_index += 1

    def outcome(self, request: ChatCompletionRequest) -> dict[str, object]:
        data = self._next("outcome")
        if "response" in data:
            response = TransportResponse.model_validate(data["response"])
            return {"response": response.model_dump(mode="json")}
        return {"failure_code": data["failure_code"], "retryable": data["retryable"]}

    def sleep(self, delay: float) -> None:
        # 실제 시간은 기다리지 않는다. 다음 표본도 같은 순서로 소비한다.
        pass

    def tool(self, call: ToolCall) -> tuple[ToolCallRecord, str]:
        data = self._next("tool")
        if data["call"] != call.model_dump(mode="json"):
            raise _Difference("tool")
        record = ToolCallRecord.model_validate(data["record"])
        output = data["output"]
        if (
            not isinstance(output, str)
            or json.loads(output) != record.result
            or record.call_id != call.id
            or record.tool_name != call.function.name
            or record.arguments != json.loads(call.function.arguments)
        ):
            raise JournalError("corrupt")
        return record, output

    def compare(self, result: InvestigationResult) -> None:
        for record in (self.source, self.expected):
            if self.event_index != len(record.events):
                raise _Difference("unused_event")
            if self.sample_index != len(record.samples):
                raise _Difference("unused_sample")
        expected = self.expected.result.model_copy(
            update={"invocation_id": self.source.invocation_id}
        )
        if result != expected:
            raise _Difference("result")


def _validated(path: Path) -> Loaded:
    record = load_journal(path)
    if record.legacy:
        raise JournalError("legacy")

    # 결과의 기대 상태와 별개로 각 입력 경계에 필요한 근거가 있는지 확인한다.
    points: Counter[str] = Counter()
    for sample in record.samples:
        if not {"turn", "attempt"} <= sample.keys():
            raise JournalError("missing")
        if type(sample["turn"]) is not int or type(sample["attempt"]) is not int:
            raise JournalError("corrupt")
        point = str(sample["point"])
        if point in {
            "before_prompt",
            "after_store",
            "before_identity",
            "before_tool",
            "dispatch",
            "before_result",
            "after_result",
            "publish",
        } and not isinstance(sample.get("expired"), bool):
            raise JournalError("missing")
        points[point] += 1

    events = Counter(kind for kind, _ in record.events)
    for point, kind in (
        ("before_prompt", "prompt"),
        ("turn_start", "prompt"),
        ("remaining", "prompt"),
        ("attempt_start", "start"),
        ("attempt_end", "outcome"),
        ("dispatch", "tool"),
    ):
        if points[point] != events[kind]:
            raise JournalError("missing")
    if not events["start"] or not points["origin"]:
        raise JournalError("missing")
    responses = sum(
        kind == "outcome" and "response" in data for kind, data in record.events
    )
    if points["after_store"] != responses or points["returned"] != responses:
        raise JournalError("missing")
    if events["wait"] != events["start"] - events["prompt"]:
        raise JournalError("missing")
    if points["after_result"] and points["publish"] < 2:
        raise JournalError("missing")
    return record


def replay_investigation(path: Path, *, expected: Path | None = None) -> Replay:
    """입력은 path에서만 공급하고 별도 기대 기록은 판정 대조에만 쓴다."""
    digest = None
    try:
        source = _validated(path)
        digest = source.digest
        reference = _validated(expected) if expected is not None else source
        inputs = source.events[0][1]
        review = AgenticReviewInput.model_validate(inputs["review"])
        definitions = inputs["tools"]
        if not isinstance(definitions, list):
            raise JournalError("corrupt")
        tools = tuple(ToolDefinition.model_validate(value) for value in definitions)
        playback = _Playback(source, reference)
        result = _run(source.invocation_id, review, tools, playback)
        playback.compare(result)
    except (OSError, _StorageFailure):
        return Replay("unreplayable", "replay_storage_failed", source_digest=digest)
    except _Difference as exc:
        return Replay("diverged", str(exc), source_digest=digest)
    except JournalError as exc:
        return Replay("unreplayable", exc.reason, source_digest=digest)
    except (KeyError, ValueError, TypeError, RecursionError, OverflowError):
        return Replay("unreplayable", "corrupt", source_digest=digest)
    return Replay("replayed", result=result, source_digest=digest)
