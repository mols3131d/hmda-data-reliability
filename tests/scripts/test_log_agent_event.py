"""Dogfooding observability hook payload contract 테스트."""

from __future__ import annotations

import importlib.util
import io
import json
import shlex
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

pytestmark = pytest.mark.component
REPOSITORY_ROOT = Path(__file__).parents[2]


def load_logger_module() -> ModuleType:
    script_path = REPOSITORY_ROOT / "scripts" / "log_agent_event.py"
    spec = importlib.util.spec_from_file_location("log_agent_event", script_path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


COPILOT_EVENTS = {
    "postToolUse": "PostToolUse",
    "agentStop": "Stop",
    "subagentStart": "SubagentStart",
    "subagentStop": "SubagentStop",
}


def test_copilot_registers_one_logger_per_event() -> None:
    hook_dir = REPOSITORY_ROOT / ".github" / "hooks"
    config = json.loads((hook_dir / "copilot-hooks.json").read_text(encoding="utf-8"))
    assert config["version"] == 1
    assert config["hooks"] == {
        event: [
            {
                "type": "command",
                "command": f"uv run python scripts/log_agent_event.py {name}",
                "cwd": ".",
                "timeoutSec": 5,
            }
        ]
        for event, name in COPILOT_EVENTS.items()
    }
    for other in hook_dir.glob("*.json"):
        if other.name != "copilot-hooks.json":
            assert "log_agent_event.py" not in other.read_text(encoding="utf-8")


@pytest.mark.parametrize(("key", "name"), COPILOT_EVENTS.items())
def test_generated_hook_logs_copilot_and_local_payloads(
    key: str, name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = REPOSITORY_ROOT / ".github" / "hooks" / "copilot-hooks.json"
    (hook,) = json.loads(config.read_text(encoding="utf-8"))["hooks"][key]
    _, _, _, script, event = shlex.split(hook["command"])
    monkeypatch.setenv("HMDA_RELIABILITY_ARTIFACTS_DIR", str(tmp_path))
    for payload in (
        {"sessionId": "shared", "toolArgs": "private", "response": "private"},
        {"session_id": "local", "hook_event_name": name, "tool_input": "private"},
    ):
        subprocess.run(
            [sys.executable, script, event],
            cwd=REPOSITORY_ROOT,
            input=json.dumps(payload),
            text=True,
            check=True,
            timeout=hook["timeoutSec"],
        )
    log = (tmp_path / "agent-events.jsonl").read_text(encoding="utf-8")
    assert "private" not in log
    records = [json.loads(line) for line in log.splitlines()]
    assert [(row["event"], row["session_id"]) for row in records] == [
        (name, "shared"),
        (name, "local"),
    ]


def test_copilot_metadata_is_allowlisted_and_mismatched_events_are_dropped() -> None:
    module = load_logger_module()
    payload = {
        "sessionId": "s1",
        "timestamp": 1234,
        "agentId": "agent-1",
        "agentName": "test",
        "agentDisplayName": {"private": True},
        "stopReason": "end_turn",
        "transcriptPath": "private",
        "response": "private",
    }
    assert module.event_from(payload, "SubagentStop") == {
        "timestamp": 1234,
        "event": "SubagentStop",
        "status": "completed",
        "session_id": "s1",
        "agent_id": "agent-1",
        "agent_name": "test",
        "stop_reason": "end_turn",
    }
    assert (
        module.event_from(payload | {"hook_event_name": "Stop"}, "SubagentStop") is None
    )
    assert module.event_from({}, "SubagentStop") is None


def test_env_example_defines_common_artifact_root() -> None:
    env_example = (REPOSITORY_ROOT / ".env.example").read_text(encoding="utf-8")

    assert 'HMDA_RELIABILITY_ARTIFACTS_DIR="./.local/artifacts"' in env_example


def test_artifact_log_path_uses_default_root() -> None:
    module = load_logger_module()

    assert module.artifact_log_path({}) == (
        REPOSITORY_ROOT / ".local" / "artifacts" / "agent-events.jsonl"
    )


def test_artifact_log_path_uses_configured_root(tmp_path: Path) -> None:
    module = load_logger_module()

    relative = module.artifact_log_path(
        {"HMDA_RELIABILITY_ARTIFACTS_DIR": "var/artifacts"}
    )
    absolute = module.artifact_log_path(
        {"HMDA_RELIABILITY_ARTIFACTS_DIR": str(tmp_path)}
    )

    assert relative == REPOSITORY_ROOT / "var" / "artifacts" / "agent-events.jsonl"
    assert absolute == tmp_path / "agent-events.jsonl"


def test_load_local_environment_reads_optional_dotenv(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = load_logger_module()
    monkeypatch.setattr(module, "REPOSITORY_ROOT", tmp_path)
    monkeypatch.delenv("HMDA_RELIABILITY_ARTIFACTS_DIR", raising=False)
    (tmp_path / ".env").write_text(
        "HMDA_RELIABILITY_ARTIFACTS_DIR=.custom/artifacts\n",
        encoding="utf-8",
    )

    module.load_local_environment()

    assert module.artifact_log_path() == (
        tmp_path / ".custom" / "artifacts" / "agent-events.jsonl"
    )


def test_post_tool_use_records_status_and_correlation_id() -> None:
    module = load_logger_module()
    payload = {
        "timestamp": "2026-08-05T10:00:00Z",
        "session_id": "session-1",
        "hook_event_name": "PostToolUse",
        "tool_name": "runTerminalCommand",
        "tool_use_id": "tool-1",
        "tool_input": {"command": "secret"},
        "tool_response": "secret output",
    }

    event = module.event_from(payload)

    assert event == {
        "timestamp": "2026-08-05T10:00:00Z",
        "event": "PostToolUse",
        "status": "success",
        "session_id": "session-1",
        "tool_name": "runTerminalCommand",
        "tool_use_id": "tool-1",
    }


def test_subagent_lifecycle_can_be_correlated_by_agent_id() -> None:
    module = load_logger_module()
    common = {
        "session_id": "session-1",
        "agent_id": "agent-1",
        "agent_type": "review-quality",
    }

    started = module.event_from(
        {
            **common,
            "timestamp": "2026-08-05T10:00:00Z",
            "hook_event_name": "SubagentStart",
        }
    )
    completed = module.event_from(
        {
            **common,
            "timestamp": "2026-08-05T10:00:03Z",
            "hook_event_name": "SubagentStop",
            "stop_hook_active": False,
            "last_assistant_message": "sensitive response",
        }
    )

    assert started == {
        "timestamp": "2026-08-05T10:00:00Z",
        "event": "SubagentStart",
        "status": "started",
        **common,
    }
    assert completed == {
        "timestamp": "2026-08-05T10:00:03Z",
        "event": "SubagentStop",
        "status": "completed",
        **common,
        "stop_hook_active": False,
    }


def test_stop_records_execution_boundary() -> None:
    module = load_logger_module()

    event = module.event_from(
        {
            "timestamp": "2026-08-05T10:00:05Z",
            "session_id": "session-1",
            "hook_event_name": "Stop",
            "stop_hook_active": False,
        }
    )

    assert event == {
        "timestamp": "2026-08-05T10:00:05Z",
        "event": "Stop",
        "status": "stopped",
        "session_id": "session-1",
        "stop_hook_active": False,
    }


def test_unsupported_event_is_ignored() -> None:
    module = load_logger_module()

    assert module.event_from({"hook_event_name": "PreToolUse"}) is None


def test_main_writes_only_sanitized_event_fields(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Hook entrypoint drops raw tool input/output before appending the ledger."""
    module = load_logger_module()
    log_path = tmp_path / "agent-events.jsonl"
    payload = {
        "timestamp": "2026-08-05T10:00:00Z",
        "session_id": "session-1",
        "hook_event_name": "PostToolUse",
        "tool_name": "runTerminalCommand",
        "tool_use_id": "tool-1",
        "tool_input": {"command": "secret"},
        "tool_response": "secret output",
    }

    monkeypatch.setattr(module, "load_local_environment", lambda: None)
    monkeypatch.setattr(module, "artifact_log_path", lambda: log_path)
    monkeypatch.setattr(module.sys, "stdin", io.StringIO(json.dumps(payload)))

    module.main()

    written = json.loads(log_path.read_text(encoding="utf-8"))
    assert written == {
        "timestamp": "2026-08-05T10:00:00Z",
        "event": "PostToolUse",
        "status": "success",
        "session_id": "session-1",
        "tool_name": "runTerminalCommand",
        "tool_use_id": "tool-1",
    }
