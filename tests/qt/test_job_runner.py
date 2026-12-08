import time
from pathlib import Path

import pytest

from studio_toolbox.core.binaries import Binary
from studio_toolbox.core.failures import FailureKind
from studio_toolbox.core.jobs import (
    ItemFinished,
    ItemOutcome,
    ItemStarted,
    ItemStatus,
    JobOutcome,
    Progress,
    ProcessSpec,
)
from studio_toolbox.runtime.binary_service import BinaryService
from studio_toolbox.runtime.job_runner import JobRunner

from .conftest import is_alive, parse_pid

DONE = ItemOutcome(ItemStatus.DONE, output_path=Path("/out/a.mp3"))


@pytest.fixture
def binaries(qtbot, fake_bin_dir):
    return BinaryService(search_dirs=(str(fake_bin_dir),), path_env="")


@pytest.fixture
def runner(binaries):
    runner = JobRunner(binaries)
    yield runner
    runner.shutdown()


class Watch:
    """Starts a pipeline and records everything the runner reports about it."""

    def __init__(self, runner: JobRunner, pipeline):
        self.events = []
        self.outcomes: list[JobOutcome] = []
        self.busy: list[bool] = []
        runner.busy_changed.connect(self.busy.append)
        self.handle = runner.start(pipeline)
        self.handle.event.connect(self.events.append)
        self.handle.finished.connect(self.outcomes.append)

    def wait(self, qtbot, timeout=10_000) -> JobOutcome:
        qtbot.waitUntil(lambda: len(self.outcomes) > 0, timeout=timeout)
        return self.outcomes[0]

    def wait_for_event(self, qtbot, event) -> None:
        qtbot.waitUntil(lambda: event in self.events, timeout=10_000)


def fake(*actions: str, **kwargs) -> ProcessSpec:
    return ProcessSpec(Binary.FFMPEG, tuple(actions), **kwargs)


def parse_percent(line: str):
    return Progress(0, int(line) / 100) if line.isdigit() else None


# -- normal runs -----------------------------------------------------------------


def test_events_are_relayed_and_the_outcome_collects_finished_items(qtbot, runner):
    results = []

    def pipeline():
        yield ItemStarted(0)
        result = yield fake("out:25", "out:not a number", "out:100", on_stdout_line=parse_percent)
        results.append(result)
        yield ItemFinished(0, DONE)

    watch = Watch(runner, pipeline())
    assert runner.is_busy
    assert watch.events == []  # nothing happens before start() has returned
    outcome = watch.wait(qtbot)

    assert watch.events == [
        ItemStarted(0),
        Progress(0, 0.25),
        Progress(0, 1.0),
        ItemFinished(0, DONE),
    ]
    assert outcome == JobOutcome(items={0: DONE}, cancelled=False, failure=None)
    assert results[0].ok
    assert watch.busy == [True, False]
    assert not runner.is_busy
    qtbot.wait(50)
    assert len(watch.outcomes) == 1


def test_process_results_are_sent_into_the_pipeline(qtbot, runner):
    results = []

    def pipeline():
        results.append((yield fake("raw:{\"title\": \"x\"}", capture_stdout=True)))
        results.append((yield fake("err:broken input", "exit:4")))
        results.append((yield ProcessSpec(Binary.YTDLP, ("out:from yt-dlp", "kill-self"))))

    outcome = Watch(runner, pipeline()).wait(qtbot)

    lookup, failed, crashed = results
    assert lookup.ok and lookup.stdout == '{"title": "x"}'
    assert (failed.ok, failed.exit_code, failed.stderr_tail) == (False, 4, "broken input\n")
    assert crashed.crashed is True
    assert outcome == JobOutcome(items={}, cancelled=False)


def test_several_items_one_failing(qtbot, runner):
    failed = ItemOutcome(ItemStatus.FAILED)

    def pipeline():
        for item, actions in enumerate([("exit:0",), ("exit:1",), ("exit:0",)]):
            yield ItemStarted(item)
            result = yield fake(*actions)
            yield ItemFinished(item, DONE if result.ok else failed)

    outcome = Watch(runner, pipeline()).wait(qtbot)
    assert outcome.items == {0: DONE, 1: failed, 2: DONE}
    assert outcome.cancelled is False


def test_pipeline_without_steps_finishes(qtbot, runner):
    def pipeline():
        return
        yield

    watch = Watch(runner, pipeline())
    assert watch.wait(qtbot) == JobOutcome(items={}, cancelled=False)
    assert watch.busy == [True, False]


def test_only_one_job_at_a_time(qtbot, runner):
    def pipeline():
        yield fake("sleep:0.2")

    watch = Watch(runner, pipeline())
    second = pipeline()
    with pytest.raises(RuntimeError, match="already running"):
        runner.start(second)
    watch.wait(qtbot)

    assert Watch(runner, second).wait(qtbot).cancelled is False  # free again afterwards


def test_missing_tool_is_reported_to_the_pipeline_and_rechecked(qtbot, runner, binaries, fake_bin_dir):
    results = []
    changes = []
    binaries.changed.connect(lambda: changes.append(None))

    def pipeline():
        results.append((yield fake("out:never runs")))

    # Uninstalled after the service last looked.
    (fake_bin_dir / "ffmpeg").unlink()
    Watch(runner, pipeline()).wait(qtbot)

    assert results[0].started is False
    assert binaries.missing([Binary.FFMPEG]) == [Binary.FFMPEG]
    assert len(changes) == 1


# -- cancel ----------------------------------------------------------------------


def test_cancel_stops_the_process_tree_and_runs_pipeline_cleanup(qtbot, runner, tmp_path, pids):
    partial = tmp_path / ".take2.partial.mp3"
    reached_end = []

    def pipeline():
        yield ItemStarted(0)
        yield fake("exit:0")
        yield ItemFinished(0, DONE)
        yield ItemStarted(1)
        try:
            yield fake(f"touch:{partial}", "ids", "spawn", "sleep:60", on_stdout_line=report_line)
            reached_end.append(True)
        finally:
            partial.unlink()

    lines = []

    def report_line(line):
        lines.append(line)

    watch = Watch(runner, pipeline())
    qtbot.waitUntil(lambda: "child-ready" in lines, timeout=10_000)
    child, grandchild = parse_pid(lines, "pid="), parse_pid(lines, "child=")
    pids += [child, grandchild]
    assert partial.exists()

    started = time.monotonic()
    runner.cancel()
    runner.cancel()  # pressing Cancel twice is harmless
    assert runner.is_busy  # asynchronous
    outcome = watch.wait(qtbot)
    qtbot.waitUntil(lambda: not is_alive(child) and not is_alive(grandchild), timeout=5000)

    assert time.monotonic() - started < 2.0
    assert outcome == JobOutcome(items={0: DONE}, cancelled=True)  # finished items are kept
    assert not partial.exists()
    assert reached_end == []
    assert watch.busy == [True, False]
    qtbot.wait(50)
    assert len(watch.outcomes) == 1


def test_cancel_takes_at_most_two_seconds_when_sigterm_is_ignored(qtbot, runner, pids):
    lines = []

    def pipeline():
        yield fake(
            "ids", "ignore-term", "spawn-stubborn", "sleep:60", on_stdout_line=lines.append
        )

    watch = Watch(runner, pipeline())
    qtbot.waitUntil(lambda: "child-ready" in lines, timeout=10_000)
    child, grandchild = parse_pid(lines, "pid="), parse_pid(lines, "child=")
    pids += [child, grandchild]

    started = time.monotonic()
    runner.cancel()
    outcome = watch.wait(qtbot)
    qtbot.waitUntil(lambda: not is_alive(child) and not is_alive(grandchild), timeout=5000)

    assert time.monotonic() - started < 2.0
    assert outcome.cancelled is True


def test_cancel_before_the_first_step(qtbot, runner):
    entered = []

    def pipeline():
        entered.append(True)
        yield fake("out:never runs")

    watch = Watch(runner, pipeline())
    runner.cancel()
    assert watch.wait(qtbot) == JobOutcome(items={}, cancelled=True)
    assert entered == []
    assert watch.busy == [True, False]


def test_cancel_from_an_event_listener_between_steps(qtbot, runner):
    cleaned_up = []
    started_second_step = []

    def pipeline():
        try:
            yield fake("exit:0")
            yield ItemFinished(0, DONE)
            yield ItemStarted(1)
            started_second_step.append(True)
            yield fake("sleep:60")
        finally:
            cleaned_up.append(True)

    watch = Watch(runner, pipeline())
    watch.handle.event.connect(
        lambda event: runner.cancel() if event == ItemFinished(0, DONE) else None
    )
    outcome = watch.wait(qtbot)

    assert outcome == JobOutcome(items={0: DONE}, cancelled=True)
    assert watch.events == [ItemFinished(0, DONE)]
    assert started_second_step == []
    assert cleaned_up == [True]
    assert len(watch.outcomes) == 1


def test_cancel_when_idle_does_nothing(qtbot, runner):
    runner.cancel()
    runner.shutdown()
    assert not runner.is_busy


# -- shutdown --------------------------------------------------------------------


def test_shutdown_is_synchronous_and_leaves_nothing_running(qtbot, runner, tmp_path, pids):
    partial = tmp_path / ".x.partial.flac"
    lines = []

    def pipeline():
        try:
            yield fake(
                f"touch:{partial}",
                "ids",
                "ignore-term",
                "spawn-stubborn",
                "sleep:60",
                on_stdout_line=lines.append,
            )
        finally:
            partial.unlink()

    watch = Watch(runner, pipeline())
    qtbot.waitUntil(lambda: "child-ready" in lines, timeout=10_000)
    child, grandchild = parse_pid(lines, "pid="), parse_pid(lines, "child=")
    pids += [child, grandchild]

    runner.shutdown()

    # All of this holds on return, without going back to the event loop.
    assert watch.outcomes == [JobOutcome(items={}, cancelled=True)]
    assert not runner.is_busy
    assert not partial.exists()
    assert not is_alive(child)
    qtbot.waitUntil(lambda: not is_alive(grandchild), timeout=1000)
    qtbot.wait(50)
    assert len(watch.outcomes) == 1
    assert watch.busy == [True, False]


def test_shutdown_before_the_first_step(qtbot, runner):
    def pipeline():
        yield fake("out:never runs")

    watch = Watch(runner, pipeline())
    runner.shutdown()
    assert watch.outcomes == [JobOutcome(items={}, cancelled=True)]
    qtbot.wait(50)
    assert len(watch.outcomes) == 1


# -- pipeline bugs -----------------------------------------------------------------


def test_pipeline_exception_becomes_an_internal_failure(qtbot, runner):
    cleaned_up = []

    def pipeline():
        try:
            yield ItemStarted(0)
            yield fake("exit:0")
            yield ItemFinished(0, DONE)
            yield ItemStarted(1)
            raise KeyError("a bug in the pipeline")
        finally:
            cleaned_up.append(True)

    watch = Watch(runner, pipeline())
    outcome = watch.wait(qtbot)

    assert outcome.cancelled is False
    assert outcome.items == {0: DONE}
    assert outcome.failure.kind is FailureKind.INTERNAL
    assert outcome.failure.message
    assert "KeyError" in outcome.failure.details
    assert "a bug in the pipeline" in outcome.failure.details
    assert "Traceback" in outcome.failure.details
    assert cleaned_up == [True]
    assert watch.busy == [True, False]
    assert len(watch.outcomes) == 1

    # The runner is still usable.
    def healthy():
        yield ItemFinished(0, DONE)

    assert Watch(runner, healthy()).wait(qtbot) == JobOutcome(items={0: DONE})


def test_exception_before_the_first_yield(qtbot, runner):
    def pipeline():
        raise RuntimeError("broken from the start")
        yield

    outcome = Watch(runner, pipeline()).wait(qtbot)
    assert outcome.failure.kind is FailureKind.INTERNAL
    assert "broken from the start" in outcome.failure.details


def test_parser_exception_stops_the_process_and_becomes_an_internal_failure(qtbot, runner, pids):
    lines = []
    reached_end = []

    def bad_parser(line):
        lines.append(line)
        if line == "boom":
            raise ValueError("cannot parse this")

    def pipeline():
        yield fake("ids", "out:boom", "sleep:60", on_stdout_line=bad_parser)
        reached_end.append(True)

    watch = Watch(runner, pipeline())
    outcome = watch.wait(qtbot, timeout=5000)
    child = parse_pid(lines, "pid=")
    pids.append(child)

    assert outcome.cancelled is False
    assert outcome.failure.kind is FailureKind.INTERNAL
    assert "cannot parse this" in outcome.failure.details
    assert reached_end == []
    assert not is_alive(child)
    assert not runner.is_busy


def test_pipeline_that_fails_during_cleanup_still_ends_the_job(qtbot, runner):
    def pipeline():
        try:
            yield fake("sleep:60")
        finally:
            raise OSError("cleanup failed")

    watch = Watch(runner, pipeline())
    qtbot.wait(100)
    runner.cancel()
    outcome = watch.wait(qtbot, timeout=5000)
    assert outcome.cancelled is True
    assert not runner.is_busy
