"""합성 조사의 생성 전용 기록과 과거 조사 결과를 로컬에서 읽는다."""

from __future__ import annotations

import hashlib
import json
import math
import re
import stat
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from hmda_reliability.reliability_ai import store
from hmda_reliability.reliability_ai.investigation.contracts import InvestigationResult
from hmda_reliability.reliability_ai.prompt import canonical_json_bytes

__all__ = ["JournalError", "Loaded", "load_journal"]

_INVOCATION = re.compile(r"inv-[0-9a-f]{32}")
_VERSION = "null-spike/v1"
_MANIFEST = "manifest.json"
_FILE_BYTES = 256 * 1024
_TOTAL_BYTES = 2 * 1024 * 1024
_FILE_COUNT = 64
_SAMPLE_COUNT = 256
# 기존 _publish 최대치 (1 MiB + 4 × 1 MiB) × (20 + 2 + 1) + 64 KiB.
_LEGACY_BYTES = 115 * 1024 * 1024 + 65536


class JournalError(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class Loaded:
    invocation_id: str
    result: InvestigationResult
    events: tuple[tuple[str, dict[str, object]], ...]
    samples: tuple[dict[str, object], ...]
    legacy: bool
    digest: str


def _read(path: Path, limit: int) -> bytes:
    try:
        if path.parent.is_symlink():
            raise JournalError("corrupt")
        info = path.lstat()
        if info.st_size > limit:
            raise JournalError("too_large")
        if not stat.S_ISREG(info.st_mode):
            raise JournalError("corrupt")
        with path.open("rb") as stream:
            data = stream.read(limit + 1)
    except FileNotFoundError as exc:
        raise JournalError("missing") from exc
    except OSError as exc:
        raise JournalError("corrupt") from exc
    if len(data) > limit:
        raise JournalError("too_large")
    return data


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _parse(data: bytes) -> dict[str, Any]:
    def unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
        result = dict(pairs)
        if len(result) != len(pairs):
            raise JournalError("corrupt")
        return result

    obj = json.loads(data.decode("utf-8"), object_pairs_hook=unique)
    if not isinstance(obj, dict):
        raise JournalError("corrupt")
    return obj


def _validate_samples(samples: list[dict[str, object]]) -> None:
    if len(samples) > _SAMPLE_COUNT:
        raise JournalError("too_large")
    if not samples:
        raise JournalError("missing")
    previous = 0.0
    for seq, sample in enumerate(samples):
        if not isinstance(sample, dict):
            raise JournalError("corrupt")
        elapsed = sample.get("elapsed")
        point = sample.get("point")
        if (
            not isinstance(point, str)
            or not point
            or not isinstance(elapsed, int | float)
            or isinstance(elapsed, bool)
            or (isinstance(elapsed, float) and not math.isfinite(elapsed))
        ):
            raise JournalError("corrupt")
        if (
            type(sample.get("seq")) is not int
            or sample["seq"] != seq
            or elapsed < previous
            or (seq == 0 and elapsed != 0)
        ):
            raise JournalError("out_of_order")
        previous = elapsed


@dataclass(frozen=True)
class _Attempts:
    turn: int = -1
    attempt: int = 0
    pending: bool = False

    def advance(self, seq: int, kind: str, data: dict[str, object]) -> _Attempts:
        if (seq == 0) != (kind == "input") or self.pending != (kind == "outcome"):
            raise JournalError("out_of_order")
        if kind in {"input", "prompt", "tool", "wait"}:
            return self
        if kind not in {"start", "outcome"}:
            raise JournalError("corrupt")
        turn, attempt = data.get("turn"), data.get("attempt")
        if type(turn) is not int or type(attempt) is not int or turn < 0 or attempt < 1:
            raise JournalError("corrupt")
        if kind == "start":
            if (turn, attempt) not in {
                (self.turn, self.attempt + 1),
                (self.turn + 1, 1),
            }:
                raise JournalError("out_of_order")
            return _Attempts(turn, attempt, pending=True)
        if (turn, attempt) != (self.turn, self.attempt):
            raise JournalError("out_of_order")
        return _Attempts(turn, attempt)


def _validate_result(result: InvestigationResult, invocation_id: str) -> None:
    if (
        result.invocation_id != invocation_id
        or result.manifest_path is not None
        or result.response_paths
        or any(turn.tool_calls_path is not None for turn in result.turns)
    ):
        raise JournalError("corrupt")


def _reference(data: bytes) -> dict[str, object]:
    return {"length": len(data), "digest": _digest(data)}


class Journal:
    """호출마다 새 디렉터리를 독점하고 시도 시작·종료를 순서대로 확정한다."""

    def __init__(self, directory: Path) -> None:
        try:
            directory.mkdir(mode=0o700, parents=True, exist_ok=False)
        except OSError as exc:
            raise JournalError("write_failed") from exc
        self.invocation_id = f"inv-{uuid.uuid4().hex}"
        self._directory = directory
        self._files: list[dict[str, object]] = []
        self._remaining = _TOTAL_BYTES
        self._attempts = _Attempts()
        self._sealed = False

    def _write(self, name: str, payload: dict[str, object]) -> bytes:
        if self._sealed:
            raise JournalError("write_failed")
        try:
            encoded = canonical_json_bytes(payload) + b"\n"
            store.write_review_json(
                self._directory / name,
                payload,
                max_record_bytes=min(_FILE_BYTES, self._remaining),
            )
        except store.InvocationEvidenceSizeError as exc:
            raise JournalError("too_large") from exc
        except store.InvocationEvidenceStoreError as exc:
            raise JournalError("write_failed") from exc
        except (ValueError, TypeError, RecursionError) as exc:
            raise JournalError("corrupt") from exc
        self._remaining -= len(encoded)
        return encoded

    def append(self, kind: str, data: dict[str, object]) -> None:
        seq = len(self._files)
        if seq >= _FILE_COUNT - 1:
            raise JournalError("too_large")
        updated = self._attempts.advance(seq, kind, data)
        encoded = self._write(
            f"event-{seq:03}.json",
            {
                "invocation_id": self.invocation_id,
                "seq": seq,
                "kind": kind,
                "data": data,
            },
        )
        self._files.append(_reference(encoded))
        self._attempts = updated

    def seal(
        self, result: InvestigationResult, samples: list[dict[str, object]]
    ) -> Path:
        if self._attempts.pending:
            raise JournalError("unknown_attempt")
        if not self._files:
            raise JournalError("missing")
        _validate_samples(samples)
        _validate_result(result, self.invocation_id)
        try:
            manifest: dict[str, object] = {
                "record_version": _VERSION,
                "invocation_id": self.invocation_id,
                "files": self._files,
                "samples": samples,
                "result": result.model_dump(mode="json"),
            }
            manifest["digest"] = _digest(canonical_json_bytes(manifest))
        except (ValueError, TypeError, RecursionError) as exc:
            raise JournalError("corrupt") from exc
        self._write(_MANIFEST, manifest)
        self._sealed = True
        return self._directory / _MANIFEST


def _read_events(
    directory: Path,
    remaining: int,
    invocation_id: str | None = None,
    files: list[dict[str, object]] | None = None,
) -> tuple[tuple[str, dict[str, object]], ...]:
    events: list[tuple[str, dict[str, object]]] = []
    attempts = _Attempts()
    # 봉인 전 중단됐어도 실제 전송 여부가 불명인 시작 기록을 찾아낸다.
    for seq in range(_FILE_COUNT if files is None else len(files)):
        try:
            raw = _read(directory / f"event-{seq:03}.json", min(remaining, _FILE_BYTES))
        except JournalError as exc:
            if exc.reason == "missing" and attempts.pending:
                raise JournalError("unknown_attempt") from exc
            raise
        remaining -= len(raw)
        event = _parse(raw)
        if type(event["seq"]) is not int or event["seq"] != seq:
            raise JournalError("out_of_order")
        if invocation_id is None:
            invocation_id = event["invocation_id"]
            if not isinstance(invocation_id, str) or not _INVOCATION.fullmatch(
                invocation_id
            ):
                raise JournalError("corrupt")
        if event["invocation_id"] != invocation_id:
            raise JournalError("corrupt")
        if files is not None and files[seq] != _reference(raw):
            raise JournalError("corrupt")
        kind, data = event["kind"], event["data"]
        if not isinstance(kind, str) or not isinstance(data, dict):
            raise JournalError("corrupt")
        attempts = attempts.advance(seq, kind, data)
        events.append((kind, data))
    if files is None:
        raise JournalError("too_large")
    if attempts.pending:
        raise JournalError("unknown_attempt")
    return tuple(events)


def load_journal(path: Path) -> Loaded:
    """경로는 호출자가 선택하며 과거 manifest 안의 파일 경로는 열지 않는다."""
    limit = _LEGACY_BYTES if path.match("inv-*.json") else _FILE_BYTES
    try:
        try:
            raw = _read(path, limit)
        except JournalError as exc:
            if exc.reason == "missing" and path.name == _MANIFEST:
                _read_events(path.parent, _TOTAL_BYTES)
            raise
        manifest = _parse(raw)
        if "record_version" not in manifest:
            if {"files", "samples", "digest"} & manifest.keys():
                raise JournalError("corrupt")
            result = InvestigationResult.model_validate(manifest["result"])
            return Loaded(
                result.invocation_id or path.stem, result, (), (), True, _digest(raw)
            )
        if manifest["record_version"] != _VERSION:
            raise JournalError("unsupported_version")
        if len(raw) > _FILE_BYTES:
            raise JournalError("too_large")
        if path.name != _MANIFEST or manifest.pop("digest") != _digest(
            canonical_json_bytes(manifest)
        ):
            raise JournalError("corrupt")
        invocation_id, files, samples = (
            manifest["invocation_id"],
            manifest["files"],
            manifest["samples"],
        )
        if (
            not isinstance(invocation_id, str)
            or _INVOCATION.fullmatch(invocation_id) is None
            or not isinstance(files, list)
            or not isinstance(samples, list)
        ):
            raise JournalError("corrupt")
        if not files:
            raise JournalError("missing")
        if len(files) >= _FILE_COUNT:
            raise JournalError("too_large")
        _validate_samples(samples)
        events = _read_events(
            path.parent, _TOTAL_BYTES - len(raw), invocation_id, files
        )
        result = InvestigationResult.model_validate(manifest["result"])
        _validate_result(result, invocation_id)
        # v1은 결과 전체를 보존한다. 누락된 값을 모델 기본값으로 채우지 않는다.
        if canonical_json_bytes(result.model_dump(mode="json")) != canonical_json_bytes(
            manifest["result"]
        ):
            raise JournalError("corrupt")
        return Loaded(
            invocation_id, result, events, tuple(samples), False, _digest(raw)
        )
    except (KeyError, ValueError, TypeError, RecursionError, OverflowError) as exc:
        raise JournalError("corrupt") from exc
