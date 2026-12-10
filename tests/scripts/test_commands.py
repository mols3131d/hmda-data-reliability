"""Subprocess contract for a locked mise-managed tool."""

from pathlib import Path

import pytest

from scripts import _commands


@pytest.mark.unit
def test_run_mise_keeps_args_and_uses_locked_resolution(monkeypatch, tmp_path):
    executable = str(tmp_path / "mise")
    monkeypatch.setattr(_commands.shutil, "which", lambda name: executable)
    calls = []

    def capture(command, *, cwd, env, check):
        assert cwd == tmp_path
        assert env["MISE_CEILING_PATHS"] == str(tmp_path.parent)
        assert env["MISE_GLOBAL_CONFIG_FILE"] == env["MISE_SYSTEM_CONFIG_FILE"]
        assert check is False
        calls.append(command)
        return type("Result", (), {"returncode": 17})()

    monkeypatch.setattr(_commands.subprocess, "run", capture)
    assert (
        _commands.run_mise(
            "rulesync", ("--config", "path with spaces.jsonc"), cwd=tmp_path
        )
        == 17
    )
    assert calls == [
        [
            executable,
            "exec",
            "--locked",
            "--",
            "rulesync",
            "--config",
            "path with spaces.jsonc",
        ]
    ]


@pytest.mark.unit
def test_run_mise_reports_missing_installation(monkeypatch):
    monkeypatch.setattr(_commands.shutil, "which", lambda name: None)
    with pytest.raises(RuntimeError, match="mise is required"):
        _commands.run_mise("rulesync", (), cwd=Path("."))
