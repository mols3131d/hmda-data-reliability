"""합성 조사 근거의 크기·순서와 무버전 결과의 읽기 호환성을 검증한다."""

import hashlib
import json
from pathlib import Path

import pytest

from hmda_reliability.reliability_ai.investigation import journal
from hmda_reliability.reliability_ai.investigation.contracts import InvestigationResult
from hmda_reliability.reliability_ai.prompt import canonical_json_bytes

pytestmark = pytest.mark.component


def test_legacy_result_is_readable_without_opening_old_paths(tmp_path: Path) -> None:
    source = tmp_path / "inv-historical.json"
    payload = {
        "result": {
            "incident_id": "old",
            "invocation_id": "inv-historical",
            "status": "error",
            "failure_code": "invalid_investigation_output",
            "turns": [{"turn": 0, "role": "assistant", "content": " {"}],
            "response_paths": [str(tmp_path / "absent")],
        }
    }
    original = json.dumps(payload).encode()
    source.write_bytes(original)

    restored = journal.load_journal(source)

    assert restored.legacy
    assert restored.invocation_id == "inv-historical"
    assert restored.result.turns[0].content == " {"
    assert restored.result.failure_code == "invalid_investigation_output"
    assert source.read_bytes() == original


def _seal(log: journal.Journal) -> Path:
    result = InvestigationResult(
        invocation_id=log.invocation_id, incident_id="synthetic", status="completed"
    )
    return log.seal(result, [{"seq": 0, "point": "origin", "elapsed": 0.0}])


def test_records_are_private_create_only_and_bound_to_the_run(tmp_path: Path) -> None:
    directory = tmp_path / "case"
    log = journal.Journal(directory)
    log.append("input", {"column": "income"})
    log.append("start", {"turn": 0, "attempt": 1})
    log.append("outcome", {"turn": 0, "attempt": 1, "content": ""})
    manifest = _seal(log)
    original = manifest.read_bytes()
    loaded = journal.load_journal(manifest)
    assert not loaded.legacy
    assert loaded.invocation_id == log.invocation_id
    assert loaded.result.invocation_id == log.invocation_id
    assert loaded.events[-1][1]["content"] == ""
    assert loaded.samples[0]["point"] == "origin"
    assert all(not path.stat().st_mode & 0o077 for path in directory.iterdir())
    with pytest.raises(journal.JournalError):
        journal.Journal(directory)
    with pytest.raises(journal.JournalError):
        _seal(log)
    with pytest.raises(journal.JournalError):
        log.append("tool", {})
    assert manifest.read_bytes() == original


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ("absent", "missing"),
        ("damaged", "corrupt"),
        ("excess", "too_large"),
        ("linked", "corrupt"),
        ("shifted", "out_of_order"),
        ("changed_result", "corrupt"),
        ("version", "unsupported_version"),
        ("downgrade", "corrupt"),
    ],
)
def test_reject_incomplete_evidence(tmp_path: Path, change: str, reason: str) -> None:
    log = journal.Journal(tmp_path / "case")
    log.append("input", {})
    log.append("prompt", {})
    manifest = _seal(log)
    event = manifest.parent / "event-000.json"
    other = event.with_name("event-001.json")
    if change == "absent":
        event.unlink()
    elif change == "damaged":
        event.write_bytes(event.read_bytes().replace(b"input", b"inpuT"))
    elif change == "excess":
        event.write_bytes(b" " * (256 * 1024 + 1))
    elif change == "linked":
        target = event.rename(tmp_path / "outside")
        event.symlink_to(target)
    elif change == "shifted":
        event.write_bytes(other.read_bytes())
    else:
        data = json.loads(manifest.read_bytes())
        if change == "changed_result":
            data["result"]["status"] = "error"
        elif change == "version":
            data["record_version"] = "null-spike/v2"
        else:
            del data["record_version"]
        manifest.write_text(json.dumps(data))
    with pytest.raises(journal.JournalError, match=reason):
        journal.load_journal(manifest)


def test_start_without_outcome_cannot_establish_delivery(tmp_path: Path) -> None:
    log = journal.Journal(tmp_path / "case")
    log.append("input", {})
    log.append("start", {"turn": 0, "attempt": 1})
    with pytest.raises(journal.JournalError, match="out_of_order"):
        log.append("outcome", {"turn": 0, "attempt": 2})
    with pytest.raises(journal.JournalError, match="unknown_attempt"):
        _seal(log)
    with pytest.raises(journal.JournalError, match="unknown_attempt"):
        journal.load_journal(tmp_path / "case/manifest.json")


@pytest.mark.parametrize(
    ("sequence", "elapsed", "reason"),
    [(0, 1.0, "out_of_order"), (1, -1.0, "out_of_order"), (1, float("inf"), "corrupt")],
)
def test_invalid_clock_is_not_published(
    tmp_path: Path, sequence: int, elapsed: float, reason: str
) -> None:
    log = journal.Journal(tmp_path / "case")
    log.append("input", {})
    result = InvestigationResult(
        invocation_id=log.invocation_id, incident_id="synthetic", status="error"
    )
    with pytest.raises(journal.JournalError, match=reason):
        log.seal(
            result,
            [
                {"seq": 0, "point": "origin", "elapsed": 0.0},
                {"seq": sequence, "point": "after", "elapsed": elapsed},
            ],
        )
    assert not (tmp_path / "case/manifest.json").exists()


def test_writes_bound_encoded_bytes_per_file_and_per_run(tmp_path: Path) -> None:
    log = journal.Journal(tmp_path / "case")
    with pytest.raises(journal.JournalError, match="too_large"):
        log.append("input", {"x": "한" * 90000})
    log.append("input", {"x": "a" * 260000})
    for _ in range(7):
        log.append("tool", {"x": "b" * 260000})
    with pytest.raises(journal.JournalError, match="too_large"):
        log.append("tool", {"x": "a" * 20000})
    assert len(list((tmp_path / "case").iterdir())) == 8


def test_file_limit_includes_the_manifest(tmp_path: Path) -> None:
    log = journal.Journal(tmp_path / "case")
    log.append("input", {})
    for _ in range(62):
        log.append("tool", {})
    with pytest.raises(journal.JournalError, match="too_large"):
        log.append("tool", {})
    assert len(journal.load_journal(_seal(log)).events) == 63


def test_legacy_manifest_has_a_separate_read_limit(tmp_path: Path) -> None:
    source = tmp_path / "inv-older.json"
    source.write_text(
        json.dumps(
            {
                "result": {"incident_id": "old", "status": "error"},
                "compiled_messages": ["a" * (256 * 1024)],
            }
        )
    )
    assert journal.load_journal(source).legacy
    with source.open("ab") as output:
        output.truncate(115 * 1024 * 1024 + 65536 + 1)
    with pytest.raises(journal.JournalError, match="too_large"):
        journal.load_journal(source)


def test_reject_foreign_results_and_paths_before_publishing(tmp_path: Path) -> None:
    log = journal.Journal(tmp_path / "case")
    log.append("input", {})
    samples: list[dict[str, object]] = [{"seq": 0, "point": "origin", "elapsed": 0.0}]
    result = InvestigationResult(
        invocation_id="other", incident_id="synthetic", status="error"
    )
    with pytest.raises(journal.JournalError, match="corrupt"):
        log.seal(result, samples)
    referencing = result.model_copy(
        update={"invocation_id": log.invocation_id, "manifest_path": tmp_path}
    )
    with pytest.raises(journal.JournalError, match="corrupt"):
        log.seal(referencing, samples)
    assert not (tmp_path / "case/manifest.json").exists()


def test_clock_sample_limit_is_inclusive(tmp_path: Path) -> None:
    log = journal.Journal(tmp_path / "case")
    log.append("input", {})
    result = InvestigationResult(
        invocation_id=log.invocation_id, incident_id="synthetic", status="error"
    )
    samples: list[dict[str, object]] = [
        {"seq": i, "point": "step", "elapsed": float(i)} for i in range(257)
    ]
    with pytest.raises(journal.JournalError, match="too_large"):
        log.seal(result, samples)
    source = log.seal(result, samples[:256])
    assert len(journal.load_journal(source).samples) == 256


@pytest.mark.parametrize(("turn", "attempt"), [(0, 1), (0, 3), (2, 1), (1, 2)])
def test_attempt_numbers_cannot_repeat_or_skip(
    tmp_path: Path, turn: int, attempt: int
) -> None:
    log = journal.Journal(tmp_path / "case")
    log.append("input", {})
    log.append("start", {"turn": 0, "attempt": 1})
    log.append("outcome", {"turn": 0, "attempt": 1, "content": ""})
    with pytest.raises(journal.JournalError, match="out_of_order"):
        log.append("start", {"turn": turn, "attempt": attempt})


def test_duplicate_manifest_keys_are_corrupt(tmp_path: Path) -> None:
    log = journal.Journal(tmp_path / "case")
    log.append("input", {})
    source = _seal(log)
    source.write_bytes(b'{"record_version":"null-spike/v2",' + source.read_bytes()[1:])
    with pytest.raises(journal.JournalError, match="corrupt"):
        journal.load_journal(source)


@pytest.mark.parametrize(
    "unsafe", ["../unsafe", "/absolute", "inv-0", "inv-" + "x" * 32]
)
def test_digest_does_not_authorize_an_unsafe_invocation_id(
    tmp_path: Path, unsafe: str
) -> None:
    log = journal.Journal(tmp_path / "case")
    log.append("input", {})
    source = _seal(log)
    # 완전한 digest를 가진 기록도 재생 저장소의 상대 경로를 결정할 수 없다.
    event_path = source.with_name("event-000.json")
    event = json.loads(event_path.read_bytes())
    event["invocation_id"] = unsafe
    raw = canonical_json_bytes(event) + b"\n"
    event_path.write_bytes(raw)
    manifest = json.loads(source.read_bytes())
    manifest["invocation_id"] = manifest["result"]["invocation_id"] = unsafe
    manifest["files"] = [
        {"length": len(raw), "digest": hashlib.sha256(raw).hexdigest()}
    ]
    del manifest["digest"]
    manifest["digest"] = hashlib.sha256(canonical_json_bytes(manifest)).hexdigest()
    source.write_bytes(canonical_json_bytes(manifest) + b"\n")

    with pytest.raises(journal.JournalError, match="corrupt"):
        journal.load_journal(source)
