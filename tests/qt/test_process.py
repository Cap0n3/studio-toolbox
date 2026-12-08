import os
import sys
import time
import unicodedata
from pathlib import Path

import pytest

from studio_toolbox.core.binaries import child_environment
from studio_toolbox.runtime.process import STDERR_TAIL_BYTES, ProcessRunner

from .conftest import is_alive, parse_pid

FAKE_TOOL = Path(__file__).parent.parent / "fakes" / "fake_tool.py"
CANCEL_LIMIT_S = 2.0


class Run:
    """A ProcessRunner on the fake tool, with everything it emitted."""

    def __init__(self, *actions: str, capture_stdout: bool = False, environment=None):
        self.lines: list[str] = []
        self.results = []
        self.runner = ProcessRunner(
            Path(sys.executable),
            [str(FAKE_TOOL), *actions],
            environment if environment is not None else child_environment(os.environ),
            capture_stdout=capture_stdout,
        )
        self.runner.stdout_line.connect(self.lines.append)
        self.runner.finished.connect(self.results.append)

    def to_end(self, qtbot):
        with qtbot.waitSignal(self.runner.finished, timeout=10_000):
            self.runner.start()
        return self.results[0]

    def start_and_wait_for(self, qtbot, text: str) -> None:
        self.runner.start()
        qtbot.waitUntil(lambda: any(text in line for line in self.lines), timeout=10_000)


def test_successful_run_reports_lines_and_exit_code(qtbot):
    run = Run("out:first", "out:second")
    result = run.to_end(qtbot)
    assert run.lines == ["first", "second"]
    assert result.ok
    assert (result.started, result.exit_code, result.crashed) == (True, 0, False)
    assert result.stdout == ""  # not captured unless asked for
    assert len(run.results) == 1


def test_lines_are_split_on_carriage_return_and_newline(qtbot):
    run = Run("raw:one\\rtwo\\r\\nthree\\n\\nfour")
    run.to_end(qtbot)
    # Empty lines are dropped; the unterminated last line is still delivered.
    assert run.lines == ["one", "two", "three", "four"]


def test_output_is_decoded_as_utf8(qtbot):
    run = Run("out:Ünïcødé 日本語")
    run.to_end(qtbot)
    # On macOS QProcess hands arguments to the child in decomposed (NFD) form,
    # so the fake tool echoes a different but equivalent string.
    assert [unicodedata.normalize("NFC", line) for line in run.lines] == ["Ünïcødé 日本語"]


def test_captured_stdout_is_returned_whole(qtbot):
    run = Run("raw:{\"a\": 1,\\n", "raw: \"b\": 2}", capture_stdout=True)
    result = run.to_end(qtbot)
    assert result.stdout == '{"a": 1,\n "b": 2}'


def test_failure_reports_exit_code_and_stderr(qtbot):
    result = Run("err:something broke", "err:badly", "exit:3").to_end(qtbot)
    assert not result.ok
    assert (result.started, result.exit_code, result.crashed) == (True, 3, False)
    assert result.stderr_tail == "something broke\nbadly\n"


def test_only_the_end_of_a_long_stderr_is_kept(qtbot):
    result = Run("err:" + "x" * (STDERR_TAIL_BYTES + 5000), "err:the end").to_end(qtbot)
    assert len(result.stderr_tail) == STDERR_TAIL_BYTES
    assert result.stderr_tail.endswith("x\nthe end\n")


def test_killed_process_is_reported_as_crashed(qtbot):
    result = Run("out:before", "kill-self").to_end(qtbot)
    assert result.started is True
    assert result.crashed is True
    assert not result.ok


@pytest.mark.parametrize("program", [None, Path("/nonexistent/dir/ffmpeg")])
def test_program_that_cannot_be_started(qtbot, program):
    runner = ProcessRunner(program, ["-version"], {})
    results = []
    runner.finished.connect(results.append)
    runner.start()
    assert results == []  # never from inside start()
    qtbot.waitUntil(lambda: len(results) == 1, timeout=5000)
    assert results[0].started is False
    assert not results[0].ok
    runner.cancel()  # harmless on a process that is not running
    runner.kill_and_wait()
    assert len(results) == 1


def test_child_gets_the_given_environment_and_no_stdin(qtbot):
    environment = child_environment({"STB_TEST_VALUE": "from the app", "PATH": "/usr/bin:/bin"})
    run = Run("env:STB_TEST_VALUE", "env:PYTHONUTF8", "env:PATH", "stdin", environment=environment)
    run.to_end(qtbot)
    assert run.lines == [
        "STB_TEST_VALUE=from the app",
        "PYTHONUTF8=1",
        "PATH=/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin",
        "stdin=",
    ]


def test_child_leads_its_own_session_and_process_group(qtbot):
    run = Run("ids")
    run.to_end(qtbot)
    ids = dict(part.split("=") for part in run.lines[0].split())
    assert ids["pid"] == ids["pgid"] == ids["sid"]
    assert int(ids["pgid"]) != os.getpgid(0)
    assert int(ids["sid"]) != os.getsid(0)


def test_cancel_kills_child_and_grandchild_within_two_seconds(qtbot, pids):
    run = Run("ids", "spawn", "sleep:60")
    run.start_and_wait_for(qtbot, "child-ready")
    child = parse_pid(run.lines, "pid=")
    grandchild = parse_pid(run.lines, "child=")
    pids += [child, grandchild]
    assert is_alive(child) and is_alive(grandchild)

    started = time.monotonic()
    with qtbot.waitSignal(run.runner.finished, timeout=5000):
        run.runner.cancel()
    qtbot.waitUntil(lambda: not is_alive(child) and not is_alive(grandchild), timeout=5000)
    elapsed = time.monotonic() - started

    assert elapsed < CANCEL_LIMIT_S
    assert elapsed < 1.0  # both honour SIGTERM, so there is no wait for SIGKILL
    assert len(run.results) == 1
    assert not run.results[0].ok


def test_cancel_kills_processes_that_ignore_sigterm_within_two_seconds(qtbot, pids):
    run = Run("ids", "ignore-term", "spawn-stubborn", "sleep:60")
    run.start_and_wait_for(qtbot, "child-ready")
    child = parse_pid(run.lines, "pid=")
    grandchild = parse_pid(run.lines, "child=")
    pids += [child, grandchild]

    started = time.monotonic()
    with qtbot.waitSignal(run.runner.finished, timeout=5000):
        run.runner.cancel()
        run.runner.cancel()  # a second request changes nothing
    qtbot.waitUntil(lambda: not is_alive(child) and not is_alive(grandchild), timeout=5000)
    elapsed = time.monotonic() - started

    assert 1.0 < elapsed < CANCEL_LIMIT_S  # SIGTERM was tried first
    assert len(run.results) == 1
    assert run.results[0].crashed is True


def test_stubborn_grandchild_dies_as_soon_as_the_child_has_gone(qtbot, pids):
    # The child honours SIGTERM, its child does not: no reason to wait 1.5 s.
    run = Run("spawn-stubborn", "sleep:60")
    run.start_and_wait_for(qtbot, "child-ready")
    grandchild = parse_pid(run.lines, "child=")
    pids.append(grandchild)

    started = time.monotonic()
    with qtbot.waitSignal(run.runner.finished, timeout=5000):
        run.runner.cancel()
    qtbot.waitUntil(lambda: not is_alive(grandchild), timeout=5000)
    assert time.monotonic() - started < 1.0


def test_grandchild_left_behind_by_a_finished_child_is_killed(qtbot, pids):
    run = Run("spawn", "sleep:0.3", "exit:5")
    result = run.to_end(qtbot)
    grandchild = parse_pid(run.lines, "child=")
    pids.append(grandchild)
    assert result.exit_code == 5
    qtbot.waitUntil(lambda: not is_alive(grandchild), timeout=2000)


def test_kill_and_wait_is_synchronous(qtbot, pids):
    run = Run("ids", "ignore-term", "spawn-stubborn", "sleep:60")
    run.start_and_wait_for(qtbot, "child-ready")
    child = parse_pid(run.lines, "pid=")
    grandchild = parse_pid(run.lines, "child=")
    pids += [child, grandchild]

    run.runner.kill_and_wait()

    assert len(run.results) == 1  # delivered before returning
    assert not run.runner.is_running
    assert not is_alive(child)
    qtbot.waitUntil(lambda: not is_alive(grandchild), timeout=1000)
    run.runner.kill_and_wait()
    assert len(run.results) == 1
