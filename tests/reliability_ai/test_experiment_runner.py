"""Offline Dataset task output and completion exit-code contracts."""

from __future__ import annotations

import os
import subprocess
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest

from hmda_reliability.reliability_ai import AgenticReviewInput
from hmda_reliability.reliability_ai.context import project_remote_output
from hmda_reliability.reliability_ai.evaluation import experiment
from hmda_reliability.reliability_ai.evaluation import setup as evaluation_setup
from hmda_reliability.reliability_ai.investigation.contracts import InvestigationResult

from .conftest import NullSpikeReviewMaterial

_REVISION = "a" * 40


@pytest.fixture
def experiment_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("OPENAI_BASE_URL", "http://localhost:11434/v1")
    monkeypatch.setenv("OPENAI_API_KEY", "test")
    monkeypatch.setenv("HMDA_RELIABILITY_ARTIFACTS_DIR", str(tmp_path))


@pytest.fixture
def fixed_revision(
    experiment_environment: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    git = MagicMock()
    git.check_output.side_effect = [_REVISION + "\n", ""]
    monkeypatch.setattr(experiment, "subprocess", git)


@pytest.fixture
def git_workspace(
    experiment_environment: None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Path:
    # 호출한 저장소의 hook 환경과 사용자 설정이 임시 Git 명령에 개입하지 않게 한다.
    for name in tuple(os.environ):
        if name.startswith("GIT_"):
            monkeypatch.delenv(name)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    return tmp_path


@pytest.mark.component
@pytest.mark.parametrize("dirty", [False, True], ids=["clean", "dirty"])
def test_experiment_records_git_revision(
    git_workspace: Path, monkeypatch: pytest.MonkeyPatch, dirty: bool
) -> None:
    subprocess.run(["git", "init", "-q"], check=True)
    tracked = git_workspace / "tracked.txt"
    tracked.write_text("initial", encoding="utf-8")
    subprocess.run(["git", "add", tracked.name], check=True)
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.com",
            "commit",
            "-qm",
            "initial",
        ],
        check=True,
    )
    head = subprocess.check_output(
        ["git", "log", "-1", "--format=%H"], text=True
    ).strip()
    if dirty:
        tracked.write_text("changed", encoding="utf-8")

    client = MagicMock()
    monkeypatch.setattr(experiment, "get_client", lambda: client)
    dataset = client.get_dataset.return_value
    item = SimpleNamespace(id="item", metadata={"synthetic": True})
    dataset.items = [item]
    dataset.run_experiment.return_value.item_results = [
        SimpleNamespace(item=item, output={"status": "completed"})
    ]

    assert experiment.main(argv=[]) == 0
    metadata = dataset.run_experiment.call_args.kwargs["metadata"]
    assert metadata["project_revision"] == (f"{head}-dirty" if dirty else head)


@pytest.mark.component
@pytest.mark.usefixtures("git_workspace")
def test_experiment_requires_revision_before_dataset_access(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = MagicMock()
    monkeypatch.setattr(experiment, "get_client", lambda: client)

    assert experiment.main(argv=[]) == 2
    client.get_dataset.assert_not_called()
    client.flush.assert_not_called()


@pytest.mark.component
def test_env_example_defines_evaluation_artifact_root() -> None:
    example = Path(__file__).resolve().parents[2] / ".env.example"
    assert 'HMDA_RELIABILITY_ARTIFACTS_DIR="./.local/artifacts"' in example.read_text(
        encoding="utf-8"
    )


@pytest.mark.parametrize(
    ("status", "flush_failed", "exit_code"),
    [("completed", False, 0), ("completed", True, 0), ("error", False, 1)],
)
@pytest.mark.unit
@pytest.mark.usefixtures("fixed_revision")
def test_experiment_preserves_investigation_output_and_exit_status(
    null_spike_review_material: NullSpikeReviewMaterial,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    status: str,
    flush_failed: bool,
    exit_code: int,
) -> None:
    material = null_spike_review_material
    review_input = AgenticReviewInput(
        incident=material.detection.incident,
        evidence=(material.detection.evidence,),
        draft=material.draft,
        project_revision="input-revision",
    )
    result = InvestigationResult.model_validate(
        {
            "incident_id": review_input.incident.incident_id,
            "status": status,
            "failure_code": "provider_timeout" if status == "error" else None,
            "findings": [
                {
                    "topic": "null_spike",
                    "description": "income requires source verification",
                    "evidence_refs": [material.detection.evidence.evidence_id],
                }
            ],
            "hypotheses": [
                {
                    "hypothesis": "source change",
                    "status": "uncertain",
                    "rationale": "source not inspected",
                }
            ],
            "uncertainties": [
                {
                    "topic": "source",
                    "description": "source state is unknown",
                    "needed_evidence": "source profile",
                }
            ],
            "tool_calls": [
                {
                    "call_id": "call-1",
                    "tool_name": "get_incident_evidence",
                    "arguments": {
                        "evidence_id": material.detection.evidence.evidence_id
                    },
                    "result": {"found": True},
                    "latency_ms": 1,
                    "status": "success",
                }
            ],
            "manifest_path": tmp_path / "investigation.json",
        }
    )
    captured: dict[str, Any] = {}
    invocation: dict[str, Any] = {}
    dataset_item = SimpleNamespace(
        id="item-1",
        input=review_input.model_dump(mode="json"),
        metadata={"synthetic": True},
        expected_output={"oracle": "never send this to investigation"},
    )

    def run_experiment(**kwargs: Any) -> SimpleNamespace:
        captured.update(kwargs["task"](item=dataset_item))
        return SimpleNamespace(
            item_results=[SimpleNamespace(item=dataset_item, output=captured)],
            format=lambda: "offline",
        )

    dataset = MagicMock()
    dataset.items = [dataset_item]
    dataset.run_experiment.side_effect = run_experiment
    client = MagicMock()
    client.get_dataset.return_value = dataset
    if flush_failed:
        client.flush.side_effect = RuntimeError("synthetic observation failure")
    monkeypatch.setattr(experiment, "get_client", lambda: client)

    def investigate(*args: Any, **kwargs: Any) -> InvestigationResult:
        assert args[0].project_revision == _REVISION
        assert "never send this" not in args[0].model_dump_json()
        invocation.update(kwargs)
        return result

    monkeypatch.setattr(experiment, "investigate_incident", investigate)

    actual_exit_code = experiment.main(
        argv=[
            "--dbt-manifest",
            "manifest.json",
            "--dbt-run-results",
            "run_results.json",
            "--prompt-version",
            "7",
            "--max-tool-calls",
            "3",
            "--workflow-budget-seconds",
            "120",
            "--max-output-tokens",
            "2048",
        ]
    )

    assert actual_exit_code == exit_code
    assert captured == {
        **project_remote_output(result.model_dump(mode="json")),
        "tool_calls_count": 1,
    }
    assert invocation["artifact_root"] == tmp_path
    assert invocation["dbt_artifact_paths"] == (
        Path("manifest.json"),
        Path("run_results.json"),
    )
    assert invocation["ai_settings"].prompt_version == 7
    assert invocation["ai_settings"].max_tool_calls == 3
    assert invocation["settings"].max_output_tokens == 2048
    assert invocation["observe_io"] is True
    selected_version = client.get_dataset.call_args.kwargs["version"]
    assert isinstance(selected_version, datetime)
    assert selected_version.tzinfo is not None
    metadata = dataset.run_experiment.call_args.kwargs["metadata"]
    assert metadata["project_revision"] == _REVISION
    assert metadata["dataset_version"] == selected_version.isoformat()
    client.create_prompt.assert_not_called()
    client.create_dataset.assert_not_called()


@pytest.mark.parametrize("returned_ids", [("first",), ("first", "first")])
@pytest.mark.unit
@pytest.mark.usefixtures("fixed_revision")
def test_experiment_rejects_missing_or_duplicated_item_results(
    monkeypatch: pytest.MonkeyPatch, returned_ids: tuple[str, ...]
) -> None:
    dataset = MagicMock()
    dataset.items = [
        SimpleNamespace(id="first", metadata={"synthetic": True}),
        SimpleNamespace(id="second", metadata={"synthetic": True}),
    ]
    dataset.run_experiment.return_value = SimpleNamespace(
        item_results=[
            SimpleNamespace(
                item=SimpleNamespace(id=item_id), output={"status": "completed"}
            )
            for item_id in returned_ids
        ],
        format=lambda: "offline partial result",
    )
    client = MagicMock()
    client.get_dataset.return_value = dataset
    monkeypatch.setattr(experiment, "get_client", lambda: client)

    assert experiment.main(argv=[]) == 1


@pytest.mark.component
def test_explicit_prompt_setup_registers_pinned_native_composition(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = MagicMock()
    client.create_prompt.return_value.version = 3
    monkeypatch.setattr(evaluation_setup, "get_client", lambda: client)

    assert evaluation_setup.main(argv=["--prompts-only"]) == 0

    registered = [call.kwargs for call in client.create_prompt.call_args_list]
    assert len(registered) == 6
    assert len({entry["name"] for entry in registered}) == 6
    chat = registered[-1]
    assert chat["name"] == "hmda-reliability-ai/investigation"
    assert chat["type"] == "chat"
    assert "|version=3@@@" in chat["prompt"][0]["content"]
    assert chat["prompt"][1] == {"role": "user", "content": "{{canonical_input}}"}
    assert chat["prompt"][2] == {"type": "placeholder", "name": "history"}
    client.create_dataset.assert_not_called()


@pytest.mark.unit
@pytest.mark.usefixtures("fixed_revision")
def test_invalid_dataset_input_is_rejected_without_invocation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    item = SimpleNamespace(
        id="invalid", input={"incident": "invalid"}, metadata={"synthetic": True}
    )
    dataset = MagicMock()
    dataset.items = [item]

    def run_experiment(**kwargs: Any) -> SimpleNamespace:
        output = kwargs["task"](item=item)
        assert output == {
            "status": "input_rejected",
            "failure_code": "invalid_review_input",
        }
        return SimpleNamespace(
            item_results=[SimpleNamespace(item=item, output=output)],
            format=lambda: "invalid input",
        )

    dataset.run_experiment.side_effect = run_experiment
    client = MagicMock()
    client.get_dataset.return_value = dataset
    monkeypatch.setattr(experiment, "get_client", lambda: client)
    invoke = MagicMock()
    monkeypatch.setattr(experiment, "investigate_incident", invoke)

    assert experiment.main(argv=[]) == 1
    invoke.assert_not_called()


@pytest.mark.parametrize(
    "metadata", [None, {}, {"synthetic": False}, {"synthetic": "true"}]
)
@pytest.mark.unit
@pytest.mark.usefixtures("fixed_revision")
def test_unapproved_dataset_stops_before_native_experiment(
    monkeypatch: pytest.MonkeyPatch, metadata: object
) -> None:
    dataset = MagicMock()
    dataset.items = [
        SimpleNamespace(id="approved", metadata={"synthetic": True}, input={}),
        SimpleNamespace(id="unapproved", metadata=metadata, input={}),
    ]
    client = MagicMock()
    client.get_dataset.return_value = dataset
    monkeypatch.setattr(experiment, "get_client", lambda: client)
    invoke = MagicMock()
    monkeypatch.setattr(experiment, "investigate_incident", invoke)

    assert experiment.main(argv=[]) == 2
    client.get_dataset.assert_called_once()
    dataset.run_experiment.assert_not_called()
    invoke.assert_not_called()
    client.flush.assert_not_called()


@pytest.mark.integration
@pytest.mark.usefixtures("fixed_revision")
@pytest.mark.parametrize(
    ("case", "fail_manifest"),
    [
        ("response", False),
        ("response", True),
        ("empty_response", False),
        ("empty_response", True),
        ("tool_calls", False),
        ("tool_calls", True),
        ("no_response", False),
        ("retained_empty", False),
    ],
)
def test_dataset_task_publishes_only_retained_responses(
    case: str,
    fail_manifest: bool,
    null_spike_review_material: NullSpikeReviewMaterial,
    native_prompt_client: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from hmda_reliability.reliability_ai import store
    from hmda_reliability.runtime_ai import provider
    from hmda_reliability.runtime_ai.contracts import (
        ToolCall,
        ToolCallFunction,
        TransportResponse,
    )

    material = null_spike_review_material
    review = AgenticReviewInput(
        incident=material.detection.incident,
        evidence=(material.detection.evidence,),
        draft=material.draft,
        project_revision=_REVISION,
    )
    item = SimpleNamespace(
        id="synthetic",
        input=review.model_dump(mode="json"),
        metadata={"synthetic": True},
    )
    dataset = native_prompt_client.get_dataset.return_value
    dataset.items = [item]
    captured: dict[str, Any] = {}

    def run_experiment(**kwargs: Any) -> SimpleNamespace:
        captured.update(kwargs["task"](item=item))
        return SimpleNamespace(
            item_results=[SimpleNamespace(item=item, output=captured)],
            format=lambda: "offline",
        )

    dataset.run_experiment.side_effect = run_experiment
    monkeypatch.setattr(experiment, "get_client", lambda: native_prompt_client)
    first = ToolCall(
        id="retained",
        function=ToolCallFunction(
            name="compare_profiles", arguments='{"column":"income"}'
        ),
    )
    second = ToolCall(
        id="unsaved",
        function=ToolCallFunction(
            name="get_incident_evidence", arguments='{"evidence_id":"unsaved"}'
        ),
    )
    failure = provider.ProviderTransportError(
        failure_code="provider_timeout", retryable=False
    )
    response = TransportResponse(
        content="" if case in {"empty_response", "retained_empty"} else "later",
        tool_calls=(second,) if case == "tool_calls" else (),
    )
    create = MagicMock(
        side_effect=[
            TransportResponse(content="first", tool_calls=(first,)),
            failure if case == "no_response" else response,
        ]
    )
    monkeypatch.setattr(provider._OpenAIChatCompletionTransport, "create", create)
    sync = store._fsync_directory

    def fail_publication(directory: Path) -> None:
        if case in {"response", "empty_response"} and list(directory.glob("*-1.txt")):
            raise OSError("response unavailable")
        if case == "tool_calls" and list(directory.glob("*-1-tool-calls.json")):
            raise OSError("tool calls unavailable")
        if (
            fail_manifest
            and directory.name == "investigations"
            and any(
                not path.name.endswith("-observations.json")
                for path in directory.glob("*.json")
            )
        ):
            raise OSError("manifest unavailable")
        sync(directory)

    monkeypatch.setattr(store, "_fsync_directory", fail_publication)
    assert experiment.main(argv=[]) == 1
    assert create.call_count == 2
    assert captured["tool_calls_count"] == 1
    assert "unsaved" not in str(captured)
    root = native_prompt_client.start_observation.return_value
    assert captured["turns"] == root.update.call_args.kwargs["output"]["turns"]
    assert captured["turns"][0]["content"] == "first"
    assert captured["turns"][1]["tool_call_id"] == "retained"
    if case == "no_response":
        assert captured["turns"][2]["failure_code"] == "provider_timeout"
        assert captured["turns"][2]["attempt_count"] == 1
    elif case == "retained_empty":
        assert captured["turns"][2]["content"] == ""
    else:
        assert len(captured["turns"]) == 2
        assert captured["failure_code"] == (
            "manifest_persistence_failed"
            if fail_manifest
            else "response_persistence_failed"
        )
