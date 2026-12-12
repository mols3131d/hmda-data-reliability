"""Enforce offline execution for AI suites and mixed flows that invoke AI."""

from __future__ import annotations

import socket
import sys
from collections.abc import Generator, Sequence
from contextvars import ContextVar
from pathlib import Path

import pytest
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SpanExportResult

_TESTS = Path(__file__).parent

_DNS_EVENTS = frozenset(
    {
        "socket.getaddrinfo",
        "socket.gethostbyaddr",
        "socket.gethostbyname",
        "socket.gethostbyname_ex",
        "socket.getnameinfo",
    }
)
_NETWORK_ATTEMPTED = pytest.StashKey[bool]()
_PROVIDER_BEFORE_PYTEST_EXPORT = pytest.StashKey[trace.TracerProvider]()
_exporting_pytest_traces = ContextVar("exporting_pytest_traces", default=False)
_active_item: pytest.Item | None = None
_offline = False


def _reject_ai_network(event: str, args: tuple[object, ...]) -> None:
    item = _active_item
    if item is None or not _offline or _exporting_pytest_traces.get():
        return

    # Both connect() and connect_ex() emit socket.connect before connecting.
    if event in _DNS_EVENTS or (
        event == "socket.connect"
        and getattr(args[0], "family", None) in (socket.AF_INET, socket.AF_INET6)
    ):
        item.stash[_NETWORK_ATTEMPTED] = True
        raise OSError("AI tests must use offline transports")


# Audit hooks are process-wide. The item wrapper limits when this one blocks I/O.
sys.addaudithook(_reject_ai_network)


def _allow_pytest_export(exporter: OTLPSpanExporter, patch: pytest.MonkeyPatch) -> None:
    export = exporter.export

    def export_traces(spans: Sequence[ReadableSpan]) -> SpanExportResult:
        token = _exporting_pytest_traces.set(True)
        try:
            return export(spans)
        finally:
            _exporting_pytest_traces.reset(token)

    patch.setattr(exporter, "export", export_traces)


@pytest.hookimpl(tryfirst=True)
def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers", "offline_ai: enforce the AI network policy in a mixed flow"
    )
    if config.getoption("export_traces", default=False):
        config.stash[_PROVIDER_BEFORE_PYTEST_EXPORT] = trace.get_tracer_provider()


def pytest_sessionstart(session: pytest.Session) -> None:
    previous_provider = session.config.stash.get(_PROVIDER_BEFORE_PYTEST_EXPORT, None)
    if previous_provider is None:
        return

    provider = trace.get_tracer_provider()
    if provider is previous_provider or not isinstance(provider, TracerProvider):
        return

    # The plugin configures the SDK provider before the session starts. Capture
    # its HTTP exporters here, before AI fixtures can add their own processors.
    patch = pytest.MonkeyPatch()
    session.config.add_cleanup(patch.undo)
    for processor in provider._active_span_processor._span_processors:
        if type(processor) is BatchSpanProcessor:
            exporter = processor.span_exporter
            if type(exporter) is OTLPSpanExporter:
                _allow_pytest_export(exporter, patch)


def _requires_offline_ai(item: pytest.Item) -> bool:
    if item.get_closest_marker("offline_ai") is not None:
        return True
    if not item.path.is_relative_to(_TESTS):
        return False
    return any(
        part in {"ai", "investigation"} or part.endswith("_ai")
        for part in item.path.parent.relative_to(_TESTS).parts
    )


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_protocol(item: pytest.Item) -> Generator[None, bool, bool]:
    global _active_item, _offline
    previous = _active_item, _offline
    _active_item, _offline = item, _requires_offline_ai(item)
    try:
        return (yield)
    finally:
        _active_item, _offline = previous


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_fixture_setup(
    request: pytest.FixtureRequest,
) -> Generator[None, object, object]:
    if not _offline or request.scope == "function":
        return (yield)

    # A broader fixture can finish during a later, ordinary test. Pytest runs
    # finalizers in reverse order, so bracket only this fixture's cleanup.
    previous = False

    def enter() -> None:
        global _offline
        nonlocal previous
        previous, _offline = _offline, True

    def leave() -> None:
        global _offline
        _offline = previous

    request.addfinalizer(leave)
    try:
        return (yield)
    finally:
        request.addfinalizer(enter)


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_makereport(
    item: pytest.Item,
) -> Generator[None, pytest.TestReport, pytest.TestReport]:
    report = yield
    if item.stash.get(_NETWORK_ATTEMPTED, False):
        item.stash[_NETWORK_ATTEMPTED] = False
        message = "AI test attempted to resolve or connect to a network endpoint"
        if report.failed:
            report.sections.append(("AI test network", message))
        else:
            # A client may swallow the OSError and the test may skip or xfail.
            report.outcome = "failed"
            report.longrepr = message
            report.__dict__.pop("wasxfail", None)
    return report
