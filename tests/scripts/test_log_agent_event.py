"""Dogfooding observability hook payload contract 테스트."""

from __future__ import annotations

import importlib.util
import io
import json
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


def test_rulesync_generates_one_copilot_hook_per_event() -> None:
    hook_dir = REPOSITORY_ROOT / ".github" / "hooks"
    config = json.loads((hook_dir / "copilot-hooks.json").read_text(encoding="utf-8"))
    assert config["version"] == 1
    command = {
        "type": "command",
        "command": "uv run python scripts/log_agent_event.py",
        "cwd": ".",
        "timeoutSec": 5,
    }
    assert config["hooks"] == {
        event: [command]
        for event in ("postToolUse", "agentStop", "subagentStart", "subagentStop")
    }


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
