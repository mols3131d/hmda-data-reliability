"""결측 급증 한 사례를 위한 고정 합성 입력과 오프라인 전송 대역."""

from __future__ import annotations

import hashlib
import json
import re
from enum import StrEnum
from importlib.resources import files
from pathlib import Path

from langfuse.api.prompts.types.prompt import Prompt_Chat
from langfuse.model import ChatPromptClient

from hmda_reliability.reliability_ai.contracts import AgenticReviewInput
from hmda_reliability.reliability_ai.investigation.tools import ToolRegistry
from hmda_reliability.reliability_ai.prompt import canonical_json_bytes
from hmda_reliability.reliability_ai.settings import ReliabilityAISettings
from hmda_reliability.runtime_ai.contracts import (
    ChatCompletionRequest,
    ToolCall,
    ToolCallFunction,
    ToolDefinition,
    TransportResponse,
)
from hmda_reliability.runtime_ai.provider import ProviderTransportError
from hmda_reliability.runtime_ai.settings import RuntimeAISettings

_INPUT_SHA256 = "ad27bf642f26bbee37956621873163d8012cc040a8ebff4b6bced726e86686b8"
MANIFEST_BYTES = canonical_json_bytes(
    {
        "sources": {"source.test.hmda_loans": {"name": "hmda_loans", "schema": "raw"}},
        "nodes": {
            "model.test.staging": {
                "name": "staging",
                "depends_on": {"nodes": ["source.test.hmda_loans"]},
            },
        },
    }
)
RESULTS_BYTES = b"{}"
PROJECTION_ID = (
    "sha256:e868902d18b393fa46f054b0faefe712b69bd40ae3420c4db3a2d3a821c37f93"
)


def configuration() -> tuple[
    ReliabilityAISettings, RuntimeAISettings, ChatPromptClient
]:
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
    return limits, settings, prompt


def snapshot(
    review: AgenticReviewInput,
    tools: tuple[ToolDefinition, ...],
    limits: ReliabilityAISettings,
    settings: RuntimeAISettings,
    prompt: ChatPromptClient,
) -> dict[str, object]:
    return {
        "case": "null-spike-zero-baseline@v1",
        "review": review.model_dump(mode="json"),
        "tools": [tool.model_dump(mode="json") for tool in tools],
        "limits": limits.sanitized_configuration(),
        "runtime": settings.model_dump(mode="json", exclude={"base_url", "api_key"}),
        "prompt": {
            "name": prompt.name,
            "version": prompt.version,
            "template": prompt.prompt,
        },
    }


def validate_profile(review: AgenticReviewInput) -> None:
    payload = review.model_dump(mode="json", exclude={"project_revision"})
    if (
        not re.fullmatch(r"[a-f0-9]{7,40}", review.project_revision)
        or hashlib.sha256(canonical_json_bytes(payload)).hexdigest() != _INPUT_SHA256
    ):
        raise ValueError("unexpected synthetic review input")


def null_spike(revision: str) -> AgenticReviewInput:
    """사례 원본이 바뀌면 동일한 버전의 새 조사를 거부한다."""
    if not isinstance(revision, str) or not re.fullmatch(r"[a-f0-9]{7,40}", revision):
        raise ValueError("invalid synthetic revision")
    cases = files("hmda_reliability.reliability_ai.evaluation").joinpath("cases.json")
    (review,) = (
        case["review_input"]
        for case in json.loads(cases.read_text(encoding="utf-8"))
        if case["case_id"] == "null-spike-zero-baseline"
        and case["case_version"] == "v1"
    )
    if hashlib.sha256(canonical_json_bytes(review)).hexdigest() != _INPUT_SHA256:
        raise ValueError("unexpected synthetic review input")
    return AgenticReviewInput.model_validate({**review, "project_revision": revision})


def synthetic_registry(
    review: AgenticReviewInput, pair: tuple[Path, Path]
) -> ToolRegistry:
    """호출자가 격리한 합성 산출물 한 쌍에만 영향 조회를 허용한다."""
    validate_profile(review)
    if pair[0].parent != pair[1].parent:
        raise ValueError("invalid synthetic projection directory")
    for path, expected in zip(pair, (MANIFEST_BYTES, RESULTS_BYTES), strict=True):
        if path.is_symlink() or not path.is_file():
            raise ValueError("invalid synthetic projection path")
        with path.open("rb") as handle:
            if handle.read(len(expected) + 1) != expected:
                raise ValueError("unexpected synthetic projection")
    return ToolRegistry.from_review_input(
        review, allowed_tools=("inspect_dbt_impact",), dbt_artifact_paths=pair
    )


class Scenario(StrEnum):
    SUCCESS = "success"
    EMPTY = "empty"
    REPEAT = "repeat"
    RETRY = "retry"
    EXPIRED = "expired"
    LATE_PUBLICATION = "late_publication"
    FAILURE = "failure"


class Simulation:
    """고정 응답과 가상 시간만 제공한다. 중단과 재시도는 조사와 adapter가 결정한다."""

    def __init__(self, scenario: Scenario) -> None:
        if not isinstance(scenario, Scenario):
            raise ValueError("invalid synthetic scenario")
        self.scenario = scenario
        self.now = 0.0
        self._attempts = 0
        self._publication_checks = 0

    def sample(self, point: str) -> float:
        if point == "after_store" and self.now == 8.0:
            self.now = 11.0 if self.scenario is Scenario.EXPIRED else 9.0
        if point == "publish" and self.scenario is Scenario.LATE_PUBLICATION:
            self._publication_checks += 1
            if self._publication_checks == 2:
                self.now = 11.0
        return self.now

    def create(self, request: ChatCompletionRequest) -> TransportResponse:
        self._attempts += 1
        if self.scenario is Scenario.FAILURE:
            self.now = 1.0
            raise ProviderTransportError(
                failure_code="provider_client_error", retryable=False
            )
        if self.scenario is Scenario.RETRY and self._attempts == 1:
            self.now = 1.0
            raise ProviderTransportError(
                failure_code="provider_timeout", retryable=True
            )

        self.now = max(self.now, 8.0)
        if self.scenario is Scenario.EMPTY:
            return TransportResponse(content="")
        if self.scenario is Scenario.REPEAT or not any(
            message.role == "tool" for message in request.messages
        ):
            call = ToolCall(
                id="impact",
                function=ToolCallFunction(
                    name="inspect_dbt_impact",
                    arguments='{"asset_name":"raw.hmda_loans"}',
                ),
            )
            return TransportResponse(content="", tool_calls=(call,))

        report = {
            "findings": [
                {
                    "topic": "income",
                    "description": "결측률이 0%에서 12%로 상승했다.",
                    "evidence_refs": ["ev_null_spike_raw_hmda_loans_2025_income"],
                }
            ],
            "hypotheses": [],
            "uncertainties": [],
        }
        return TransportResponse(content=canonical_json_bytes(report).decode("utf-8"))
