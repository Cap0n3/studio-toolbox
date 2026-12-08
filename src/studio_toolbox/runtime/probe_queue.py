"""Inspecting added files with ffprobe, a few at a time, without threads."""

from __future__ import annotations

import os
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal

from studio_toolbox.core.binaries import Binary, child_environment
from studio_toolbox.core.ffmpeg import probe_args
from studio_toolbox.core.jobs import ProcessResult
from studio_toolbox.core.media import MediaInfo, ProbeError, parse_ffprobe_json
from studio_toolbox.runtime.binary_service import BinaryService
from studio_toolbox.runtime.process import ProcessRunner

MAX_PARALLEL = 4
TIMEOUT_S = 10.0
_TIMEOUT_CHECK_MS = 250


@dataclass(frozen=True)
class ProbeResult:
    path: Path
    media: MediaInfo | None  # None: the file was not accepted
    reason: str | None  # why not, in plain language


@dataclass
class _Running:
    index: int
    deadline: float
    timed_out: bool = False


class ProbeQueue(QObject):
    """Probes one batch of files at a time."""

    progress = Signal(int, int)  # done, total
    batch_finished = Signal(list)  # list[ProbeResult], in input order

    def __init__(
        self,
        binaries: BinaryService,
        max_parallel: int = MAX_PARALLEL,
        timeout_s: float = TIMEOUT_S,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._binaries = binaries
        self._max_parallel = max_parallel
        self._timeout_s = timeout_s
        self._paths: list[Path] = []
        self._results: list[ProbeResult | None] = []
        self._next = 0
        self._running: dict[ProcessRunner, _Running] = {}
        self._timeout_timer = QTimer(self)
        self._timeout_timer.setInterval(_TIMEOUT_CHECK_MS)
        self._timeout_timer.timeout.connect(self._cancel_overdue)

    @property
    def is_busy(self) -> bool:
        return bool(self._paths)

    def probe(self, paths: Sequence[Path]) -> None:
        """Probe `paths` (absolute); `batch_finished` follows from the event loop."""
        if self.is_busy:
            raise RuntimeError("A batch is already being probed")
        if not paths:
            QTimer.singleShot(0, self, self._emit_empty_batch)
            return
        self._paths = list(paths)
        self._results = [None] * len(self._paths)
        self._next = 0
        self._timeout_timer.start()
        self._fill()

    def shutdown(self) -> None:
        """Stop all probes now, without reporting a batch. For application quit."""
        self._timeout_timer.stop()
        running = list(self._running)
        self._running.clear()  # their results are no longer wanted
        self._paths = []
        self._results = []
        for runner in running:
            runner.kill_and_wait()
            runner.deleteLater()

    def _emit_empty_batch(self) -> None:
        self.batch_finished.emit([])

    def _fill(self) -> None:
        while self._next < len(self._paths) and len(self._running) < self._max_parallel:
            index = self._next
            self._next += 1
            runner = ProcessRunner(
                self._binaries.status(Binary.FFPROBE).path,
                probe_args(self._paths[index]),
                child_environment(os.environ),
                capture_stdout=True,
                parent=self,
            )
            self._running[runner] = _Running(index, time.monotonic() + self._timeout_s)
            # A bound method, not a closure over the runner (see BinaryService.refresh).
            runner.finished.connect(self._on_finished)
            runner.start()

    def _cancel_overdue(self) -> None:
        now = time.monotonic()
        for runner, state in self._running.items():
            if not state.timed_out and now >= state.deadline:
                state.timed_out = True
                runner.cancel()

    def _on_finished(self, result: ProcessResult) -> None:
        runner = self.sender()
        state = self._running.pop(runner, None)
        if state is None:
            return  # stopped by shutdown()
        runner.deleteLater()
        path = self._paths[state.index]
        self._results[state.index] = self._interpret(path, state, result)

        done = sum(result is not None for result in self._results)
        self.progress.emit(done, len(self._paths))
        if done < len(self._paths):
            self._fill()
            return
        results = list(self._results)
        self._timeout_timer.stop()
        self._paths = []
        self._results = []
        self.batch_finished.emit(results)

    def _interpret(self, path: Path, state: _Running, result: ProcessResult) -> ProbeResult:
        if state.timed_out:
            return ProbeResult(path, None, "Reading the file took too long.")
        if not result.started:
            # ffprobe vanished since it was last checked; let the UI know.
            self._binaries.refresh_paths()
            return ProbeResult(path, None, "ffprobe could not be started.")
        if not result.ok:
            return ProbeResult(
                path, None, "The file is damaged or not in a format FFmpeg can read."
            )
        try:
            return ProbeResult(path, parse_ffprobe_json(result.stdout), None)
        except ProbeError as exc:
            return ProbeResult(path, None, str(exc))
