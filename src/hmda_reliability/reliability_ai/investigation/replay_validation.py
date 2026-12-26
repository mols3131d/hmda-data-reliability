"""재생 전 원본과 기대 기록에 같은 v1 필드·순서·시간 제약을 적용한다."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Literal

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    PositiveFloat,
    ValidationError,
)

from hmda_reliability.reliability_ai.contracts import AgenticReviewInput, NullSpikeFacts
from hmda_reliability.reliability_ai.investigation import synthetic
from hmda_reliability.reliability_ai.investigation.contracts import ToolCallRecord
from hmda_reliability.reliability_ai.investigation.journal import (
    JournalError,
    Loaded,
    load_journal,
)
from hmda_reliability.reliability_ai.prompt import canonical_json_bytes
from hmda_reliability.runtime_ai.contracts import (
    ChatMessage,
    ToolCall,
    ToolDefinition,
    TransportResponse,
    TransportTimeouts,
)


class _Fields(BaseModel):
    model_config = ConfigDict(
        extra="forbid", frozen=True, strict=True, allow_inf_nan=False
    )


class _Facts(NullSpikeFacts):
    target_column: str


class _Provenance(_Fields):
    kind: Literal["current_artifact_projection"]
    source: Literal["dbt_artifact"]
    projection_id: str
    observed_at: AwareDatetime
    lineage_id: Literal["lineage_raw_hmda_loans_2025"]


class _Impact(_Fields):
    asset_name: Literal["raw.hmda_loans"]
    partition: Literal["2025"]
    downstream_assets: tuple[Literal["staging"]]
    omitted_assets: int = Field(ge=0, le=0)
    impact_status: Literal["downstream_observed"]
    provenance: _Provenance


def _check_projection(record: ToolCallRecord) -> None:
    impact = _Impact.model_validate_json(
        canonical_json_bytes(record.result), strict=True
    )
    if (
        impact.provenance.projection_id != synthetic.PROJECTION_ID
        or record.status != "success"
        or record.tool_name != "inspect_dbt_impact"
        or record.arguments != {"asset_name": impact.asset_name}
    ):
        raise JournalError("unexpected_projection")


def validate_tool(call: ToolCall, record: ToolCallRecord, output: str) -> None:
    """도구의 원본 기록과 모델에 준 결과를 저장 전과 재생 전에 대조한다."""
    try:
        _check_projection(record)
        if (
            call != synthetic.IMPACT_CALL
            or record.call_id != call.id
            or record.tool_name != call.function.name
            or canonical_json_bytes(record.arguments)
            != canonical_json_bytes(json.loads(call.function.arguments))
            or canonical_json_bytes(record.result)
            != canonical_json_bytes(json.loads(output))
        ):
            raise JournalError("corrupt")
    except (ValueError, TypeError, RecursionError) as exc:
        raise JournalError("corrupt") from exc


class _Input(_Fields):
    case: Literal["null-spike-zero-baseline@v1"]
    review: AgenticReviewInput
    tools: tuple[ToolDefinition]
    limits: dict[str, object]
    runtime: dict[str, object]
    prompt: dict[str, object]


class _Turn(_Fields):
    turn: int = Field(ge=0, lt=4)


class _Prompt(_Turn):
    messages: tuple[ChatMessage, ...] = Field(min_length=1)
    digest: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")


class _Attempt(_Turn):
    attempt: int = Field(ge=1, le=2)


class _Start(_Attempt):
    elapsed: float = Field(ge=0)
    request_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    timeout: TransportTimeouts


class _Response(_Attempt):
    elapsed: float = Field(ge=0)
    response: TransportResponse


def validate_response(response: TransportResponse) -> None:
    # 허용한 합성 자료만 보관한다. 응답에 섞인 임의 본문이나 요청 ID도 거절한다.
    if response not in (
        synthetic.EMPTY_RESPONSE,
        synthetic.IMPACT_RESPONSE,
        synthetic.REPORT_RESPONSE,
    ):
        raise JournalError("unexpected_response")


def validate_failure(code: str, retryable: bool) -> None:
    """합성 v1에서 제공하는 전송 실패 두 종류의 정규화 계약을 검사한다."""
    allowed = {"provider_timeout": True, "provider_client_error": False}
    if code not in allowed or allowed[code] is not retryable:
        raise JournalError("inconsistent_failure")


class _Failure(_Attempt):
    elapsed: float = Field(ge=0)
    failure_code: str
    retryable: bool


class _Wait(_Attempt):
    delay: PositiveFloat


class _Tool(_Turn):
    call: ToolCall
    record: ToolCallRecord
    output: str


_FIELDS: dict[str, type[_Fields]] = {
    "input": _Input,
    "prompt": _Prompt,
    "start": _Start,
    "wait": _Wait,
    "tool": _Tool,
}
_FOLLOWING = {
    "input": {"prompt"},
    "prompt": {"start"},
    "start": {"outcome"},
    "outcome": {"wait", "tool", None},
    "wait": {"start"},
    "tool": {"prompt"},
}
_GATES = {
    "before_prompt",
    "after_store",
    "before_identity",
    "before_tool",
    "dispatch",
    "before_result",
    "after_result",
    "publish",
}


def _event(kind: str, data: dict[str, object]) -> _Fields:
    if kind == "outcome":
        schema = _Response if "response" in data else _Failure
    else:
        schema = _FIELDS[kind]
    try:
        raw = canonical_json_bytes(data)
        # 프로필은 날짜와 열거형을 복원하는 자체 입력 검증기를 사용한다.
        event = schema.model_validate_json(
            raw, strict=None if schema is _Input else True
        )
        if isinstance(event, _Input):
            synthetic.validate_profile(event.review)
            expected = synthetic.snapshot(
                event.review, event.tools, *synthetic.configuration()
            )
            if canonical_json_bytes(expected) != raw:
                raise JournalError("corrupt")
        elif canonical_json_bytes(event.model_dump(mode="json")) != raw:
            raise JournalError("corrupt")
        return event
    except ValidationError as exc:
        if any(error["type"] == "missing" for error in exc.errors()):
            raise JournalError("missing") from exc
        raise JournalError("corrupt") from exc


class _Timeline:
    """사건에 속한 시각 표본을 순서대로 읽는다. 기대 판정은 실행에 쓰지 않는다."""

    def __init__(self, record: Loaded) -> None:
        self.samples = record.samples
        self.index = 0
        self.turn = -1
        self.attempt = 0

    def read(self, point: str) -> float:
        if self.index >= len(self.samples):
            raise JournalError("missing")
        sample = self.samples[self.index]
        self.index += 1
        if not {"turn", "attempt"} <= sample.keys():
            raise JournalError("missing")
        if type(sample["turn"]) is not int or type(sample["attempt"]) is not int:
            raise JournalError("corrupt")
        if sample["point"] != point:
            if not any(
                (s["point"], s.get("turn"), s.get("attempt"))
                == (point, self.turn, self.attempt)
                for s in self.samples[self.index :]
            ):
                raise JournalError("missing")
            raise JournalError("out_of_order")
        if (sample["turn"], sample["attempt"]) != (self.turn, self.attempt):
            raise JournalError("out_of_order")
        if point in _GATES and "expired" not in sample:
            raise JournalError("missing")
        keys = {"point", "turn", "attempt", "seq", "elapsed"}
        if point in _GATES:
            keys.add("expired")
        if sample.keys() != keys or type(sample.get("expired", False)) is not bool:
            raise JournalError("corrupt")
        elapsed = sample["elapsed"]
        if not isinstance(elapsed, int | float):
            raise JournalError("corrupt")
        return elapsed

    def group(self, *points: str) -> None:
        for point in points:
            self.read(point)

    def bind(self, event: _Fields, following: str | None) -> None:
        if isinstance(event, _Prompt):
            self.turn += 1
            self.attempt = 0
        if isinstance(event, _Turn) and event.turn != self.turn:
            raise JournalError("out_of_order")
        if isinstance(event, _Start):
            self.attempt += 1
        if isinstance(event, _Attempt) and event.attempt != self.attempt:
            raise JournalError("out_of_order")

        if isinstance(event, _Input):
            self.read("origin")
        elif isinstance(event, _Prompt):
            self.group(
                "before_prompt", "turn_start", "remaining", "provider", "provider"
            )
            digest = hashlib.sha256(
                canonical_json_bytes(event.model_dump(mode="json")["messages"])
            ).hexdigest()
            if event.digest != "sha256:" + digest:
                raise JournalError("corrupt")
        elif isinstance(event, _Start):
            if event.elapsed != self.read("attempt_start"):
                raise JournalError("corrupt")
        elif isinstance(event, (_Failure, _Response)):
            if event.elapsed != self.read("attempt_end"):
                raise JournalError("corrupt")
            if isinstance(event, _Failure):
                validate_failure(event.failure_code, event.retryable)
                if event.retryable and following is None:
                    raise JournalError("missing")
                if following == "wait" and not event.retryable:
                    raise JournalError("inconsistent_failure")
                if following is None:
                    self.group("provider", "provider")
                elif following != "wait":
                    raise JournalError("out_of_order")
            else:
                validate_response(event.response)
                self.group("provider", "returned", "after_store")
                if following == "wait":
                    raise JournalError("out_of_order")
                if following is None:
                    if event.response.tool_calls and self.turn:
                        self.read("before_identity")
                    elif event.response.content:
                        self.group(
                            "before_result", "after_result", "publish", "publish"
                        )
        elif isinstance(event, _Wait):
            # v1의 가상 시계는 sleep 외에는 이 두 provider 표본 사이에서 흐르지 않는다.
            before = self.read("provider")
            after = self.read("provider")
            if after <= before or after != before + event.delay:
                raise JournalError("inconsistent_wait")
        elif isinstance(event, _Tool):
            self.group("before_identity", "before_tool", "dispatch")
            validate_tool(event.call, event.record, event.output)


def _check_turn_links(record: Loaded) -> None:
    # 저장된 턴과 사건의 참조만 확인한다. 최종 성공·실패는 루프에서 다시 판정한다.
    assistants = [turn for turn in record.result.turns if turn.role == "assistant"]
    tools = [turn for turn in record.result.turns if turn.role == "tool"]
    outcomes = {data["turn"]: data for kind, data in record.events if kind == "outcome"}
    observed = [data for kind, data in record.events if kind == "tool"]
    if (
        len(assistants) != len(outcomes)
        or len(tools) != len(observed)
        or len(record.result.tool_calls) != len(observed)
    ):
        raise JournalError("missing")
    for index, turn in enumerate(assistants):
        last = outcomes[index]
        if turn.turn != index or turn.attempt_count != last["attempt"]:
            raise JournalError("out_of_order")
        if "response" in last:
            response = TransportResponse.model_validate(last["response"])
            calls = [call.model_dump(mode="json") for call in response.tool_calls]
            if turn.content != response.content or canonical_json_bytes(
                turn.tool_calls
            ) != canonical_json_bytes(calls):
                raise JournalError("corrupt")
    for data, turn, tool in zip(observed, tools, record.result.tool_calls, strict=True):
        if (
            data["turn"] != turn.turn
            or data["output"] != turn.content
            or turn.tool_call_id != tool.call_id
            or canonical_json_bytes(tool.model_dump(mode="json"))
            != canonical_json_bytes(data["record"])
        ):
            raise JournalError("corrupt")


def validated_record(path: Path) -> Loaded:
    record = load_journal(path)
    if record.legacy:
        raise JournalError("legacy")
    if record.result.facts:
        _Facts.model_validate(record.result.facts, strict=True)
    for tool in record.result.tool_calls:
        _check_projection(tool)
    timeline = _Timeline(record)
    for index, (kind, data) in enumerate(record.events):
        following = (
            record.events[index + 1][0] if index + 1 < len(record.events) else None
        )
        if following not in _FOLLOWING[kind]:
            raise JournalError(
                "missing" if following is None or kind == "outcome" else "out_of_order"
            )
        timeline.bind(_event(kind, data), following)
    if timeline.index != len(record.samples):
        raise JournalError("out_of_order")
    _check_turn_links(record)
    return record
