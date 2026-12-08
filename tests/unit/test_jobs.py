import dataclasses
from pathlib import Path

import pytest

from studio_toolbox.core.binaries import Binary
from studio_toolbox.core.jobs import (
    ItemFinished,
    ItemOutcome,
    ItemStarted,
    ItemStatus,
    JobOutcome,
    Pipeline,
    ProcessResult,
    ProcessSpec,
    Progress,
)


@pytest.mark.parametrize(
    ("result", "ok"),
    [
        (ProcessResult(started=True, exit_code=0, crashed=False), True),
        (ProcessResult(started=True, exit_code=1, crashed=False), False),
        (ProcessResult(started=True, exit_code=0, crashed=True), False),
        (ProcessResult(started=False, exit_code=0, crashed=False), False),
    ],
)
def test_process_result_ok(result, ok):
    assert result.ok is ok


def test_process_spec_defaults():
    spec = ProcessSpec(Binary.FFMPEG, ("-version",))
    assert spec.on_stdout_line is None
    assert spec.capture_stdout is False


def test_types_are_immutable():
    with pytest.raises(dataclasses.FrozenInstanceError):
        Progress(0, 0.5).fraction = 0.6
    with pytest.raises(dataclasses.FrozenInstanceError):
        JobOutcome().cancelled = True


def test_job_outcome_defaults():
    outcome = JobOutcome()
    assert outcome.items == {}
    assert outcome.cancelled is False
    assert outcome.failure is None


def test_a_pipeline_is_driven_with_send_and_cleaned_up_with_close():
    """The protocol the runner relies on, shown with a minimal pipeline."""
    cleaned_up = []

    def pipeline() -> Pipeline:
        try:
            yield ItemStarted(0)
            result = yield ProcessSpec(Binary.FFMPEG, ("in", "out"))
            status = ItemStatus.DONE if result.ok else ItemStatus.FAILED
            yield ItemFinished(0, ItemOutcome(status, output_path=Path("/out/x.mp3")))
        finally:
            cleaned_up.append(True)

    job = pipeline()
    assert next(job) == ItemStarted(0)
    assert isinstance(job.send(None), ProcessSpec)
    finished = job.send(ProcessResult(started=True, exit_code=0, crashed=False))
    assert finished.outcome.status is ItemStatus.DONE
    with pytest.raises(StopIteration):
        job.send(None)
    assert cleaned_up == [True]

    cancelled = pipeline()
    next(cancelled)
    cancelled.send(None)  # now waiting for a process result
    cancelled.close()
    assert cleaned_up == [True, True]
