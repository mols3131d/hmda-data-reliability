"""Check that direct AI test runs fail even when a client handles a socket error."""

from pathlib import Path

import pytest

pytest_plugins = ("pytester",)


@pytest.mark.component
@pytest.mark.parametrize(
    ("domain", "phase", "operation", "outcomes"),
    [
        ("reliability_ai", "setup", "getaddrinfo", {"errors": 1}),
        ("reliability_ai", "call", "connect", {"failed": 1}),
        ("runtime_ai", "call_skip", "gethostbyname", {"failed": 1}),
        ("runtime_ai", "call_xfail", "getaddrinfo", {"failed": 1}),
        ("runtime_ai", "teardown", "getaddrinfo", {"passed": 1, "errors": 1}),
        ("other", "call", "getaddrinfo", {"passed": 1}),
        ("runtime_ai", "call", "unix_connect", {"passed": 1}),
    ],
)
def test_network_policy_applies_to_ai_test_phases(
    pytester: pytest.Pytester,
    domain: str,
    phase: str,
    operation: str,
    outcomes: dict[str, int],
) -> None:
    pytester.makeconftest(
        Path(__file__).with_name("conftest.py").read_text(encoding="utf-8")
    )
    pytester.makeini("[pytest]\nmarkers = unit: isolated test")
    test_dir = pytester.path / domain
    test_dir.mkdir()
    test_file = test_dir / "test_client.py"
    operation_result = test_dir / "socket-result.txt"
    test_file.write_text(
        f"""
import socket
import sys
from pathlib import Path
from socket import getaddrinfo, gethostbyname
from types import SimpleNamespace

import pytest


def try_network():
    try:
        if {operation!r} == 'getaddrinfo':
            getaddrinfo('127.0.0.1', 9, flags=socket.AI_NUMERICHOST)
        elif {operation!r} == 'gethostbyname':
            gethostbyname('127.0.0.1')
        elif {operation!r} == 'unix_connect':
            sys.audit('socket.connect', SimpleNamespace(family=socket.AF_UNIX), 'local')
        else:
            sys.audit(
                'socket.connect',
                SimpleNamespace(family=socket.AF_INET),
                ('127.0.0.1', 9),
            )
    except OSError as error:
        result = f'{{type(error).__name__}}: {{error}}'
    else:
        result = 'returned'
    result_path = Path(__file__).with_name({operation_result.name!r})
    result_path.write_text(result, encoding='utf-8')


@pytest.fixture(scope='module')
def client():
    if {phase!r} == 'setup':
        try_network()
    yield
    if {phase!r} == 'teardown':
        try_network()


@pytest.mark.unit
@pytest.mark.xfail({phase!r} == 'call_xfail', reason='unrelated expected failure')
def test_client(client):
    if {phase!r}.startswith('call'):
        try_network()
    if {phase!r} == 'call_skip':
        pytest.skip('client unavailable')
""",
        encoding="utf-8",
    )

    result = pytester.runpytest_subprocess(
        f"{test_file}::test_client", "-m", "unit", "-q"
    )

    result.assert_outcomes(**outcomes)
    observed_result = operation_result.read_text(encoding="utf-8")
    if outcomes == {"passed": 1}:
        assert observed_result == "returned"
        assert result.ret == pytest.ExitCode.OK
    else:
        assert observed_result == "OSError: AI tests must use offline transports"
        assert result.ret == pytest.ExitCode.TESTS_FAILED
        result.stdout.fnmatch_lines(["*AI test attempted to resolve or connect*"])


@pytest.mark.component
@pytest.mark.parametrize("selection", ["node", "marker", "parallel"])
def test_moved_ai_and_mixed_flows_stay_offline(
    pytester: pytest.Pytester, selection: str
) -> None:
    pytester.makeconftest(
        Path(__file__).with_name("conftest.py").read_text(encoding="utf-8")
    )
    pytester.makeini(
        "[pytest]\naddopts = --strict-markers\nmarkers = integration: mixed flow"
    )
    suites = ["reliability_ai", "runtime_ai", "investigation", "system"]
    nodes = []
    for suite in suites:
        directory = pytester.path / suite
        directory.mkdir()
        sample = directory / f"test_{suite}.py"
        nodes.append(f"{sample}::test_flow")
        sample.write_text(
            f"""
import os
import socket
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest


def provider(phase):
    client = SimpleNamespace(family=socket.AF_INET6)
    try:
        sys.audit("socket.connect", client, ("::1", 9))
    except OSError as error:
        observed = f"{{type(error).__name__}}: {{error}}"
    else:
        observed = "returned"
    worker = os.environ.get("PYTEST_XDIST_WORKER", "serial")
    Path(__file__).with_name(phase).write_text(worker + "/" + observed)


@pytest.fixture
def client(request):
    if request.param == "setup":
        provider("setup")
    yield lambda: provider("call") if request.param == "call" else None
    if request.param == "teardown":
        provider("teardown")


def investigate(client):
    client()


@pytest.mark.integration
{"@pytest.mark.offline_ai" if suite == "system" else ""}
@pytest.mark.parametrize("client", ["setup", "call", "teardown"], indirect=True)
def test_flow(client):
    investigate(client)


def test_unselected():
    pytest.fail("selection leaked")
""",
            encoding="utf-8",
        )

    args = nodes if selection == "node" else ["-m", "integration"]
    if selection == "parallel":
        args.extend(["-n", "2"])
    result = pytester.runpytest_subprocess(*args, "-q", "-p", "no:sugar")

    for suite in suites:
        for phase in ("setup", "call", "teardown"):
            evidence = (pytester.path / suite / phase).read_text()
            worker, observed = evidence.split("/", 1)
            assert observed == "OSError: AI tests must use offline transports", (
                suite,
                phase,
            )
            if selection == "parallel":
                assert worker.startswith("gw")
    result.assert_outcomes(passed=4, failed=4, errors=8)
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    assert result.stdout.str().count("AI test attempted to resolve or connect") >= 12


@pytest.mark.component
def test_ai_fixture_cleanup_after_an_ordinary_test(pytester: pytest.Pytester) -> None:
    pytester.makeconftest(
        Path(__file__).with_name("conftest.py").read_text(encoding="utf-8")
    )
    pytester.makeini("[pytest]\naddopts = --strict-markers")
    pytester.makepyfile(
        """
        import sys
        from pathlib import Path
        import pytest

        def probe(name):
            try:
                sys.audit("socket.getaddrinfo", "127.0.0.1", 9, 0, 0, 0)
            except OSError as exc:
                Path(name).write_text(f"{type(exc).__name__}: {exc}")
            else:
                Path(name).write_text("returned")

        @pytest.fixture(scope="module")
        def ai_client():
            yield
            probe("cleanup")

        @pytest.fixture(scope="module")
        def ordinary():
            yield
            probe("ordinary_cleanup")

        @pytest.mark.offline_ai
        def test_flow(ai_client):
            pass

        def test_other(ordinary):
            probe("ordinary")
        """
    )
    result = pytester.runpytest_subprocess("-q")
    assert (pytester.path / "cleanup").read_text() == (
        "OSError: AI tests must use offline transports"
    )
    for name in ("ordinary", "ordinary_cleanup"):
        assert (pytester.path / name).read_text() == "returned"
    result.assert_outcomes(passed=2, errors=1)
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    result.stdout.fnmatch_lines(["*AI test attempted to resolve or connect*"])
