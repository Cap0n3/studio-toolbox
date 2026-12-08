"""Driving one pipeline at a time on QProcess."""

from __future__ import annotations

import logging
import os
import traceback

from PySide6.QtCore import QObject, QTimer, Signal

from studio_toolbox.core.binaries import child_environment
from studio_toolbox.core.failures import Failure, FailureKind, make_failure
from studio_toolbox.core.jobs import (
    ItemFinished,
    ItemOutcome,
    JobEvent,
    JobOutcome,
    Pipeline,
    ProcessResult,
    ProcessSpec,
)
from studio_toolbox.runtime.binary_service import BinaryService
from studio_toolbox.runtime.process import ProcessRunner

log = logging.getLogger(__name__)


class JobHandle(QObject):
    """What the caller of `JobRunner.start` listens to."""

    event = Signal(object)  # JobEvent
    finished = Signal(object)  # JobOutcome, emitted exactly once


class _Job:
    def __init__(self, pipeline: Pipeline) -> None:
        self.pipeline = pipeline
        self.handle = JobHandle()
        self.items: dict[int, ItemOutcome] = {}
        self.spec: ProcessSpec | None = None
        self.process: ProcessRunner | None = None
        self.cancel_requested = False
        self.internal_error: str | None = None  # traceback of a pipeline bug


class JobRunner(QObject):
    """Runs pipelines, one at a time for the whole app.

    The first step of a job runs from the event loop, after `start` has
    returned, so the caller can connect to the handle without missing events.
    """

    busy_changed = Signal(bool)

    def __init__(self, binaries: BinaryService, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._binaries = binaries
        self._job: _Job | None = None

    @property
    def is_busy(self) -> bool:
        return self._job is not None

    def start(self, pipeline: Pipeline) -> JobHandle:
        if self._job is not None:
            raise RuntimeError("A job is already running")
        job = _Job(pipeline)
        self._job = job
        self.busy_changed.emit(True)
        QTimer.singleShot(0, self, lambda: self._advance(job, None))
        return job.handle

    def cancel(self) -> None:
        """Stop the running job. Asynchronous: `finished` follows within about 2 s."""
        job = self._job
        if job is None or job.cancel_requested:
            return
        job.cancel_requested = True
        if job.process is not None:
            job.process.cancel()  # the job ends when the process result arrives
        else:
            # Between steps, or called from a slot while an event is being
            # delivered: end the job once the current call stack has unwound.
            QTimer.singleShot(0, self, lambda: self._end_if_stopped(job))

    def shutdown(self) -> None:
        """Stop the running job before returning. For application quit."""
        job = self._job
        if job is None:
            return
        job.cancel_requested = True
        if job.process is not None:
            job.process.kill_and_wait()  # delivers the result, which ends the job
        if job is self._job:
            # No process was running, or it did not report back in time.
            if job.process is not None:
                job.process.deleteLater()
                job.process = None
            self._end_if_stopped(job)

    # -- driving the generator -------------------------------------------------

    def _advance(self, job: _Job, result: ProcessResult | None) -> None:
        """Resume the pipeline until it asks for a process or ends."""
        if job is not self._job or self._end_if_stopped(job):
            return
        try:
            while True:
                yielded = job.pipeline.send(result)
                result = None
                if isinstance(yielded, ProcessSpec):
                    self._start_process(job, yielded)
                    return
                self._emit_event(job, yielded)
                if job.cancel_requested:
                    return  # cancel() was called by a listener; it scheduled the end
        except StopIteration:
            self._finish(job, JobOutcome(items=dict(job.items)))
        except Exception:
            job.internal_error = traceback.format_exc()
            log.exception("Pipeline raised")
            self._end_if_stopped(job)

    def _start_process(self, job: _Job, spec: ProcessSpec) -> None:
        process = ProcessRunner(
            self._binaries.status(spec.binary).path,
            spec.args,
            child_environment(os.environ),
            capture_stdout=spec.capture_stdout,
            parent=self,
        )
        job.spec = spec
        job.process = process
        # Bound methods, not lambdas: a closure stored in the process's own
        # connections would keep objects alive from inside it, which crashes
        # PySide when the process object is deleted.
        process.stdout_line.connect(self._on_stdout_line)
        process.finished.connect(self._on_process_finished)
        process.start()

    def _job_of_sender(self) -> _Job | None:
        """The current job, if the signal being handled comes from its process."""
        job = self._job
        if job is None or job.process is None or job.process is not self.sender():
            return None
        return job

    def _on_stdout_line(self, line: str) -> None:
        job = self._job_of_sender()
        if job is None or job.spec is None or job.spec.on_stdout_line is None:
            return
        if self._stopping(job):
            return
        try:
            event = job.spec.on_stdout_line(line)
        except Exception:
            # A parser that raises is a pipeline bug like any other.
            job.internal_error = traceback.format_exc()
            log.exception("Output parser raised")
            job.process.cancel()
            return
        if event is not None:
            self._emit_event(job, event)

    def _on_process_finished(self, result: ProcessResult) -> None:
        job = self._job_of_sender()
        if job is None:
            return
        job.process.deleteLater()
        job.process = None
        job.spec = None
        if not result.started:
            # The tool vanished since it was last checked; let the UI know.
            self._binaries.refresh_paths()
        self._advance(job, result)

    def _emit_event(self, job: _Job, event: JobEvent) -> None:
        if isinstance(event, ItemFinished):
            job.items[event.item] = event.outcome
        job.handle.event.emit(event)

    # -- ending ------------------------------------------------------------------

    @staticmethod
    def _stopping(job: _Job) -> bool:
        return job.cancel_requested or job.internal_error is not None

    def _end_if_stopped(self, job: _Job) -> bool:
        """End a job that was cancelled or broke, once no process is running."""
        if job is not self._job or not self._stopping(job) or job.process is not None:
            return job is not self._job
        failure: Failure | None = None
        if job.internal_error is not None:
            failure = make_failure(FailureKind.INTERNAL, details=job.internal_error)
        self._finish(
            job,
            JobOutcome(items=dict(job.items), cancelled=failure is None, failure=failure),
        )
        return True

    def _finish(self, job: _Job, outcome: JobOutcome) -> None:
        try:
            # Runs the pipeline's `finally` blocks (removing partial files).
            job.pipeline.close()
        except Exception:
            log.exception("Pipeline raised while being closed")
        self._job = None
        self.busy_changed.emit(False)
        job.handle.finished.emit(outcome)
