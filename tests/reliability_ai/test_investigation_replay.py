"""합성 조사 하나의 필수 근거와 오프라인 재생을 실제 조사·재시도 경계에서 검증한다."""

import hashlib
import json
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from hmda_reliability.reliability_ai.investigation import replay, synthetic
from hmda_reliability.reliability_ai.investigation.journal import load_journal

pytestmark = pytest.mark.integration


@pytest.fixture
def pair(tmp_path: Path) -> tuple[Path, Path]:
    manifest = tmp_path / "manifest.json"
    results = tmp_path / "run_results.json"
    manifest.write_bytes(synthetic.MANIFEST_BYTES)
    results.write_bytes(synthetic.RESULTS_BYTES)
    return manifest, results


def _record(root: Path, pair: tuple[Path, Path], scenario: synthetic.Scenario) -> Path:
    return replay.record_null_spike(
        root, revision="c5cae6bc", pair=pair, scenario=scenario
    )


def test_deadline_is_decided_after_retaining_the_same_response(
    tmp_path: Path, pair: tuple[Path, Path]
) -> None:
    fast_path = _record(tmp_path / "fast", pair, synthetic.Scenario.SUCCESS)
    late_path = _record(tmp_path / "late", pair, synthetic.Scenario.EXPIRED)
    fast = load_journal(fast_path)
    late = load_journal(late_path)

    assert fast.result.turns[0] == late.result.turns[0]
    assert fast.result.turns[0].latency_ms == 8000
    assert fast.result.turns[0].tool_calls
    assert fast.result.status == "completed"
    assert len(fast.result.tool_calls) == 1
    assert late.result.status == "budget_exhausted"
    assert late.result.failure_code == "workflow_budget_exhausted"
    assert not late.result.tool_calls
    for record, seconds in [(fast, 9), (late, 11)]:
        gate = next(s for s in record.samples if s["point"] == "after_store")
        assert gate["elapsed"] == seconds
        assert gate["expired"] is (seconds >= 10)


@pytest.mark.parametrize(
    ("case", "status", "failure"),
    [
        (synthetic.Scenario.SUCCESS, "completed", None),
        (synthetic.Scenario.RETRY, "completed", None),
        (synthetic.Scenario.EMPTY, "error", "invalid_investigation_output"),
        (synthetic.Scenario.FAILURE, "error", "provider_client_error"),
        (synthetic.Scenario.REPEAT, "tool_cycle_detected", "duplicate_tool_call_cycle"),
        (synthetic.Scenario.EXPIRED, "budget_exhausted", "workflow_budget_exhausted"),
        (
            synthetic.Scenario.LATE_PUBLICATION,
            "budget_exhausted",
            "workflow_budget_exhausted",
        ),
    ],
)
def test_recompute_terminal_state(
    tmp_path: Path,
    pair: tuple[Path, Path],
    case: synthetic.Scenario,
    status: str,
    failure: str | None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from hmda_reliability.reliability_ai.execution import service as execution
    from hmda_reliability.reliability_ai.investigation import service
    from hmda_reliability.runtime_ai import provider

    path = _record(tmp_path / "evidence", pair, case)
    original = load_journal(path)
    assert original.result.status == status
    assert original.result.failure_code == failure
    pair[0].write_bytes(b'{"nodes":{}}')
    target = tmp_path / "target"
    target.write_bytes(b"synthetic-income")
    approval = tmp_path / "approval"
    approval.write_bytes(b"pending")

    def snapshot() -> dict[Path, bytes]:
        return {
            file: file.read_bytes() for file in tmp_path.rglob("*") if file.is_file()
        }

    before = snapshot()

    def forbidden(*args: object, **kwargs: object) -> None:
        pytest.fail("external boundary crossed")

    monkeypatch.setattr(service, "get_client", forbidden)
    monkeypatch.setattr(provider, "OpenAI", forbidden)
    monkeypatch.setattr(synthetic.Simulation, "create", forbidden)
    monkeypatch.setattr(synthetic, "null_spike", forbidden)
    monkeypatch.setattr(service.ToolRegistry, "execute", forbidden)
    monkeypatch.setattr(execution, "execute_delegated_task", forbidden)
    monkeypatch.setattr(execution, "execute_approved_backfill", forbidden)
    replayed = replay.replay_investigation(path)
    assert snapshot() == before
    assert replayed.status == "replayed"
    assert replayed.result == original.result
    if status == "completed":
        assert replayed.result.facts["current_null_rate"] == 0.12
        assert replayed.result.findings[0].evidence_refs == (
            "ev_null_spike_raw_hmda_loans_2025_income",
        )
        tool = replayed.result.tool_calls[0]
        assert tool.result["downstream_assets"] == ["staging"]
        assert tool.result["provenance"]["projection_id"] == synthetic.PROJECTION_ID
    if case is synthetic.Scenario.LATE_PUBLICATION:
        assert [s["elapsed"] for s in original.samples if s["point"] == "publish"] == [
            9,
            11,
        ]


def test_first_difference_is_the_decision_after_store(
    tmp_path: Path, pair: tuple[Path, Path]
) -> None:
    fast = _record(tmp_path / "fast", pair, synthetic.Scenario.SUCCESS)
    late = _record(tmp_path / "late", pair, synthetic.Scenario.EXPIRED)
    comparison = replay.replay_investigation(late, expected=fast)
    assert comparison.status == "diverged"
    assert comparison.reason == "after_store"


def test_replay_rejects_incomplete_evidence(tmp_path: Path) -> None:
    missing = replay.replay_investigation(tmp_path / "manifest.json")
    assert (missing.status, missing.reason) == ("unreplayable", "missing")
    legacy = tmp_path / "inv-old.json"
    legacy.write_text('{"result":{"status":"completed","incident_id":"i"}}')
    result = replay.replay_investigation(legacy)
    assert (result.status, result.reason) == ("unreplayable", "legacy")


def test_retry_timeout_and_backoff_are_individually_bound(
    tmp_path: Path, pair: tuple[Path, Path]
) -> None:
    path = _record(tmp_path / "retry", pair, synthetic.Scenario.RETRY)
    run = load_journal(path)
    starts = [event for kind, event in run.events if kind == "start"]
    assert [(e["turn"], e["attempt"], e["elapsed"]) for e in starts] == [
        (0, 1, 0),
        (0, 2, 1.25),
        (1, 1, 9),
    ]
    assert starts[0]["request_digest"] == starts[1]["request_digest"]
    assert starts[1]["timeout"] == dict(connect=8.75, read=8.75, write=8.75, pool=8.75)
    assert [e for kind, e in run.events if kind == "wait"] == [
        {"turn": 0, "attempt": 1, "delay": 0.25}
    ]
    assert next(e for kind, e in run.events if kind == "outcome") == {
        "turn": 0,
        "attempt": 1,
        "failure_code": "provider_timeout",
        "retryable": True,
        "elapsed": 1,
    }
    artifacts = b"".join(file.read_bytes() for file in path.parent.iterdir())
    for private in (
        str(tmp_path),
        "api_key",
        "base_url",
        "offline.invalid",
        "oracle",
        "unused",
        "/home/",
    ):
        assert private.encode() not in artifacts


@pytest.mark.parametrize("point", ["outcome", "seal", "observation", "response"])
def test_failed_writes_do_not_invalidate_older_records(
    tmp_path: Path, pair: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch, point: str
) -> None:
    from unittest.mock import patch

    from hmda_reliability.reliability_ai import store
    from hmda_reliability.reliability_ai.investigation.journal import JournalError

    original = _record(tmp_path / "older", pair, synthetic.Scenario.SUCCESS)
    root = tmp_path / "new"
    write = store.write_review_json
    calls = 0

    def fail(
        path: Path,
        payload: dict[str, object],
        *,
        max_record_bytes: int,
        deadline: float | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> Path:
        nonlocal calls
        if (
            (point == "outcome" and payload.get("kind") == "outcome")
            or (point == "seal" and path.name == "manifest.json")
            or (point == "observation" and path.name.endswith("-observations.json"))
            or (point == "response" and path.name.endswith("-tool-calls.json"))
        ):
            calls += 1
            raise store.InvocationEvidenceWriteError("synthetic interruption")
        return write(
            path,
            payload,
            max_record_bytes=max_record_bytes,
            deadline=deadline,
            clock=clock,
        )

    with patch.object(store, "write_review_json", side_effect=fail):
        if point == "observation":
            assert (
                load_journal(
                    _record(root, pair, synthetic.Scenario.RETRY)
                ).result.status
                == "completed"
            )
        else:
            with pytest.raises(JournalError):
                _record(root, pair, synthetic.Scenario.RETRY)
            assert not (root / "manifest.json").exists()
    assert calls == 1

    def no_record(*args: object, **kwargs: object) -> None:
        pytest.fail("attempted to extend the original evidence")

    monkeypatch.setattr(replay.Journal, "append", no_record)
    monkeypatch.setattr(synthetic.Simulation, "create", no_record)
    check = replay.replay_investigation(root / "manifest.json")
    if point == "observation":
        assert check.status == "replayed"
    else:
        assert check.status == "unreplayable"
        if point == "outcome":
            assert check.reason == "unknown_attempt"
        else:
            assert b"inspect_dbt_impact" in b"".join(
                f.read_bytes()
                for f in root.glob("event-*.json")
                if b'"kind":"outcome"' in f.read_bytes()
            )
    assert replay.replay_investigation(original).status == "replayed"


def test_terminal_expectation_never_drives_replay(
    tmp_path: Path, pair: tuple[Path, Path]
) -> None:

    path = _record(tmp_path / "altered", pair, synthetic.Scenario.EMPTY)
    manifest = json.loads(path.read_bytes())
    manifest["result"].update(status="completed", failure_code=None)
    _reseal(path, manifest)
    check = replay.replay_investigation(path)
    assert (check.status, check.reason) == ("diverged", "result")


def _reseal(path: Path, manifest: dict[str, Any]) -> None:
    from hmda_reliability.reliability_ai.prompt import canonical_json_bytes

    del manifest["digest"]
    manifest["digest"] = hashlib.sha256(canonical_json_bytes(manifest)).hexdigest()
    path.write_bytes(canonical_json_bytes(manifest) + b"\n")


@pytest.mark.parametrize("change", ["truncated", "changed"])
def test_required_publication_clock_and_first_difference(
    tmp_path: Path, pair: tuple[Path, Path], change: str
) -> None:
    path = _record(tmp_path / "case", pair, synthetic.Scenario.SUCCESS)
    manifest = json.loads(path.read_bytes())
    assert manifest["samples"][-1]["point"] == "publish"
    if change == "truncated":
        manifest["samples"].pop()
    else:
        manifest["samples"][-1]["elapsed"] = 11.0
    _reseal(path, manifest)
    comparison = replay.replay_investigation(path)
    if change == "truncated":
        assert (comparison.status, comparison.reason) == ("unreplayable", "missing")
    else:
        assert (comparison.status, comparison.reason) == ("diverged", "publish")


@pytest.mark.parametrize("failure", ["directory", "manifest", "response"])
def test_local_replay_failure_is_distinct_from_different_decisions(
    tmp_path: Path, pair: tuple[Path, Path], failure: str
) -> None:
    from unittest.mock import patch

    from hmda_reliability.reliability_ai import store

    path = _record(tmp_path / "complete", pair, synthetic.Scenario.SUCCESS)
    if failure == "directory":
        error = patch.object(replay, "TemporaryDirectory", side_effect=OSError("temp"))
    elif failure == "manifest":
        error = patch.object(
            store,
            "write_review_json",
            side_effect=store.InvocationEvidenceWriteError("temp"),
        )
    else:
        error = patch.object(
            store.InvocationResponseStore,
            "write",
            side_effect=store.InvocationEvidenceWriteError("temp"),
        )
    with error:
        comparison = replay.replay_investigation(path)
    assert comparison.status == "unreplayable"
    assert comparison.reason == "replay_storage_failed"
    assert replay.replay_investigation(path).status == "replayed"


@pytest.mark.parametrize(
    "change",
    [
        "tool",
        "clock_context",
        "wait",
        "after_store",
        "provider",
        "start.timeout",
        "start.elapsed",
        "before_tool",
        "start.request_digest",
        "wait.delay",
        "prompt.digest",
        "outcome.elapsed",
        "tool.output",
    ],
)
def test_expected_evidence_must_also_be_complete(
    tmp_path: Path, pair: tuple[Path, Path], change: str
) -> None:
    path = _record(tmp_path / "complete", pair, synthetic.Scenario.RETRY)
    source = load_journal(path)
    partial = replay.Journal(tmp_path / "incomplete")
    for name, data in source.events:
        if change == name:
            continue
        kind, _, key = change.partition(".")
        if kind == name:
            del data[key]
        partial.append(name, data)
    samples = list(source.samples)
    if change == "clock_context":
        del samples[1]["turn"]
    if change in {"after_store", "provider", "before_tool"}:
        samples.pop(next(i for i, s in enumerate(samples) if s["point"] == change))
        for index, sample in enumerate(samples):
            sample["seq"] = index
    shortened = partial.seal(
        source.result.model_copy(update={"invocation_id": partial.invocation_id}),
        samples,
    )
    for check in (
        replay.replay_investigation(shortened),
        replay.replay_investigation(path, expected=shortened),
    ):
        assert (check.status, check.reason) == ("unreplayable", "missing")


@pytest.mark.parametrize(
    "change",
    [
        "before_wait",
        "compressed",
        "timeout",
        "digest",
        "elapsed",
        "delay",
        "turn",
        "reordered",
        "expired",
        "limits",
        "response_type",
        "missing_status",
        "projection_id",
        "observed_at",
        "empty_projection",
        "client_retry",
        "timeout_not_retryable",
        "nonretry_with_wait",
        "omitted_assets",
    ],
)
def test_invalid_record_cannot_be_used_as_source_or_reference(
    tmp_path: Path, pair: tuple[Path, Path], change: str
) -> None:
    original = _record(tmp_path / "complete", pair, synthetic.Scenario.RETRY)
    source = load_journal(original)
    altered = replay.Journal(tmp_path / "invalid")
    samples = list(source.samples)
    if change == "before_wait":
        samples[8]["elapsed"] = 1.25
    elif change == "compressed":
        for index in (9, 10):
            samples[index]["elapsed"] = 1.0
    elif change == "turn":
        samples[2]["turn"] = False
    elif change == "reordered":
        samples[2]["point"], samples[3]["point"] = (
            samples[3]["point"],
            samples[2]["point"],
        )
    elif change == "expired":
        samples[1]["expired"] = 0
    for name, data in source.events:
        if change == "limits" and name == "input":
            data["limits"] = {}
        if change == "response_type" and name == "outcome" and "response" in data:
            data["response"] = {"content": False}
        if name == "tool" and change in {
            "projection_id",
            "observed_at",
            "empty_projection",
            "omitted_assets",
        }:
            projection = data["record"]
            assert isinstance(projection, dict)
            result = projection["result"]
            if change == "omitted_assets":
                result["omitted_assets"] = False
            else:
                if change == "empty_projection":
                    result.clear()
                else:
                    del result["provenance"][change]
                data["output"] = json.dumps(result)
        if change == "missing_status" and name == "tool":
            data["record"] = {"call_id": "impact"}
        if name == "start" and data["turn"] == 0:
            if change == "compressed" and data["attempt"] == 2:
                data["elapsed"] = 1.0
                data["timeout"] = dict.fromkeys(
                    ["read", "write", "connect", "pool"], 9.0
                )
            if change == "digest":
                data["request_digest"] = "invalid"
            if change == "timeout":
                data["timeout"] = {"read": "10"}
            if change == "elapsed":
                data["elapsed"] = False
        if name == "outcome" and "failure_code" in data:
            if change in {"client_retry", "nonretry_with_wait"}:
                data["failure_code"] = "provider_client_error"
            if change in {"timeout_not_retryable", "nonretry_with_wait"}:
                data["retryable"] = False
        if name == "wait" and change == "delay":
            data["delay"] = "0.25"
        altered.append(name, data)
    path = altered.seal(
        source.result.model_copy(update={"invocation_id": altered.invocation_id}),
        samples,
    )
    assert replay.replay_investigation(path).status == "unreplayable"
    assert replay.replay_investigation(original, expected=path).status == "unreplayable"


@pytest.mark.parametrize("field", ["failure_code", "turns", "tool_calls", "facts"])
def test_v1_result_cannot_fill_in_missing_evidence_from_defaults(
    tmp_path: Path, pair: tuple[Path, Path], field: str
) -> None:
    source = _record(tmp_path / "case", pair, synthetic.Scenario.SUCCESS)
    manifest = json.loads(source.read_bytes())
    del manifest["result"][field]
    _reseal(source, manifest)
    assert replay.replay_investigation(source).status == "unreplayable"


@pytest.mark.parametrize("change", ["baseline", "omitted", "observed_at"])
def test_bool_is_not_a_numeric_fact_and_tool_provenance_is_required(
    tmp_path: Path, pair: tuple[Path, Path], change: str
) -> None:
    valid = _record(tmp_path / "normal", pair, synthetic.Scenario.SUCCESS)
    path = _record(tmp_path / "case", pair, synthetic.Scenario.SUCCESS)
    manifest = json.loads(path.read_bytes())
    result = manifest["result"]
    if change == "baseline":
        result["facts"]["baseline_null_rate"] = False
    else:
        tool = result["tool_calls"][0]["result"]
        if change == "omitted":
            tool["omitted_assets"] = False
        else:
            del tool["provenance"]["observed_at"]
    _reseal(path, manifest)
    assert replay.replay_investigation(path).status == "unreplayable"
    assert replay.replay_investigation(valid, expected=path).status == "unreplayable"


@pytest.mark.parametrize("field", ["observed_at", "projection_id", "lineage_id"])
def test_recording_rejects_incomplete_tool_projection_before_write(
    tmp_path: Path, pair: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch, field: str
) -> None:
    from hmda_reliability.reliability_ai.investigation.contracts import ToolCallRecord
    from hmda_reliability.reliability_ai.investigation.tools import ToolRegistry
    from hmda_reliability.runtime_ai.contracts import ToolCall

    execute = ToolRegistry.execute

    def incomplete(
        registry: ToolRegistry, call: ToolCall
    ) -> tuple[ToolCallRecord, str]:
        record, _ = execute(registry, call)
        if field == "lineage_id":
            record.result["provenance"][field] = "/private/secret"
        else:
            del record.result["provenance"][field]
        return record, json.dumps(record.result)

    monkeypatch.setattr(ToolRegistry, "execute", incomplete)
    directory = tmp_path / "case"
    with pytest.raises(replay.JournalError):
        _record(directory, pair, synthetic.Scenario.SUCCESS)
    assert all(
        json.loads(event.read_bytes())["kind"] != "tool"
        for event in directory.glob("event-*.json")
    )
    assert not (directory / "manifest.json").exists()


@pytest.mark.parametrize(
    ("code", "retryable"),
    [
        ("provider_client_error", True),
        ("provider_timeout", False),
    ],
)
def test_invalid_transport_failure_stops_before_writing_the_outcome(
    tmp_path: Path,
    pair: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
    code: str,
    retryable: bool,
) -> None:
    from hmda_reliability.runtime_ai.provider import ProviderTransportError

    def inconsistent(*args: object) -> None:
        raise ProviderTransportError(failure_code=code, retryable=retryable)

    monkeypatch.setattr(synthetic.Simulation, "create", inconsistent)
    root = tmp_path / "record"
    with pytest.raises(replay.JournalError):
        _record(root, pair, synthetic.Scenario.RETRY)
    assert [
        json.loads(event.read_bytes())["kind"]
        for event in sorted(root.glob("event-*.json"))
    ] == ["input", "prompt", "start"]
    check = replay.replay_investigation(root / "manifest.json")
    assert (check.status, check.reason) == ("unreplayable", "unknown_attempt")


@pytest.mark.parametrize(
    ("case", "count"),
    [(synthetic.Scenario.SUCCESS, 11), (synthetic.Scenario.RETRY, 10)],
)
def test_prefix_inconsistent_with_remaining_turns_cannot_be_a_reference(
    tmp_path: Path, pair: tuple[Path, Path], case: synthetic.Scenario, count: int
) -> None:
    original = _record(tmp_path / "original", pair, case)
    clipped = _record(tmp_path / "clipped", pair, case)
    manifest = json.loads(clipped.read_bytes())
    manifest["files"] = manifest["files"][:4]
    manifest["samples"] = manifest["samples"][:count]
    _reseal(clipped, manifest)
    assert replay.replay_investigation(clipped).status == "unreplayable"
    assert (
        replay.replay_investigation(original, expected=clipped).status == "unreplayable"
    )


def test_turn_retains_the_same_typed_calls_as_the_attempt(
    tmp_path: Path, pair: tuple[Path, Path]
) -> None:
    path = _record(tmp_path / "case", pair, synthetic.Scenario.SUCCESS)
    manifest = json.loads(path.read_bytes())
    manifest["result"]["turns"][0]["tool_calls"][0]["id"] = False
    _reseal(path, manifest)
    assert replay.replay_investigation(path).status == "unreplayable"


@pytest.mark.parametrize("field", ["content", "trace_id", "raw_tool_calls"])
def test_unapproved_response_cannot_enter_private_files(
    tmp_path: Path, pair: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch, field: str
) -> None:
    from hmda_reliability.runtime_ai.contracts import TransportResponse

    def invalid(*args: object) -> TransportResponse:
        return TransportResponse(content="").model_copy(
            update={field: "/private/secret"}
        )

    monkeypatch.setattr(synthetic.Simulation, "create", invalid)
    root = tmp_path / "record"
    with pytest.raises(replay.JournalError):
        _record(root, pair, synthetic.Scenario.EMPTY)
    assert not any(b"/private/" in f.read_bytes() for f in root.iterdir())
