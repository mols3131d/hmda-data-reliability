"""조사 테스트의 고정 설정과 요청을 기록하는 오프라인 전송 대역."""

from __future__ import annotations

from hmda_reliability.runtime_ai.contracts import (
    ChatCompletionRequest,
    TransportResponse,
)
from hmda_reliability.runtime_ai.settings import RuntimeAISettings

EMPTY_REPORT = '{"findings":[],"hypotheses":[],"uncertainties":[]}'


def investigation_settings() -> RuntimeAISettings:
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
            raise RuntimeError("no more scripted responses")
        return self.responses.pop(0)
