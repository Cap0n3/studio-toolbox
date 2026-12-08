"""Running one external process without blocking the GUI thread."""

from __future__ import annotations

import logging
import os
import re
import signal
from collections.abc import Mapping, Sequence
from pathlib import Path

from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, QTimer, Signal

from studio_toolbox.core.jobs import ProcessResult

log = logging.getLogger(__name__)

KILL_DELAY_MS = 1500  # grace period between SIGTERM and SIGKILL on cancel
STDERR_TAIL_BYTES = 64 * 1024

_LINE_BREAK = re.compile(rb"[\r\n]")


class ProcessRunner(QObject):
    """One run of one child process.

    The child leads its own session and process group, so that cancelling
    reaches everything it started (yt-dlp runs ffmpeg and deno) and not just
    the direct child. All knowledge of process groups stays in this class.

    `finished` is emitted exactly once per `start()`, always from the event
    loop, including when the program cannot be started.

    On macOS, QProcess passes arguments to the child in decomposed Unicode
    form (NFD). That is harmless for paths, but text that ends up inside a
    file (for example a `-metadata title=...` value) arrives decomposed.
    """

    stdout_line = Signal(str)  # one line, split on \n or \r, without the break
    finished = Signal(object)  # ProcessResult

    def __init__(
        self,
        program: Path | None,
        args: Sequence[str],
        environment: Mapping[str, str],
        capture_stdout: bool = False,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._program = program
        self._capture_stdout = capture_stdout
        self._pid = 0  # also the process group id, since the child leads its session
        self._done = False
        self._line_buffer = bytearray()
        self._stdout = bytearray()
        self._stderr = bytearray()

        self._kill_timer = QTimer(self)
        self._kill_timer.setSingleShot(True)
        self._kill_timer.setInterval(KILL_DELAY_MS)
        self._kill_timer.timeout.connect(self._kill_group)

        self._process = QProcess(self)
        self._process.setArguments(list(args))
        process_environment = QProcessEnvironment()
        for name, value in environment.items():
            process_environment.insert(name, value)
        self._process.setProcessEnvironment(process_environment)
        self._process.setStandardInputFile(QProcess.nullDevice())
        self._process.setUnixProcessParameters(QProcess.UnixProcessFlag.CreateNewSession)
        self._process.readyReadStandardOutput.connect(self._read_stdout)
        self._process.readyReadStandardError.connect(self._read_stderr)
        self._process.errorOccurred.connect(self._on_error)
        self._process.finished.connect(self._on_finished)

    @property
    def is_running(self) -> bool:
        return self._process.state() != QProcess.ProcessState.NotRunning

    def start(self) -> None:
        if self._program is None:
            # Deferred so that `finished` never fires inside the caller's start().
            QTimer.singleShot(0, self, self._finish_not_started)
            return
        self._process.setProgram(str(self._program))
        self._process.start()
        self._pid = self._process.processId()

    def cancel(self) -> None:
        """Ask the process group to stop; force it after KILL_DELAY_MS.

        Asynchronous: `finished` follows when the child has gone.
        """
        if not self.is_running or self._kill_timer.isActive():
            return
        self._signal_group(signal.SIGTERM)
        self._kill_timer.start()

    def kill_and_wait(self, timeout_ms: int = 2000) -> None:
        """Kill the process group now and block until the child has gone.

        For application shutdown only. `finished` is emitted before this returns.
        """
        if self._done:
            return
        if not self.is_running:
            self._finish_not_started()
            return
        self._kill_group()
        if not self._process.waitForFinished(timeout_ms):
            log.error("Process %s did not exit after SIGKILL", self._program)

    def _kill_group(self) -> None:
        self._signal_group(signal.SIGKILL)

    def _signal_group(self, signum: signal.Signals) -> None:
        if not self._pid:
            return
        try:
            os.killpg(self._pid, signum)
        except ProcessLookupError:
            # Either everything has already gone, or the child was forked a
            # moment ago and has not created its session yet. In the second
            # case the group does not exist, but the child itself does.
            if self.is_running:
                try:
                    os.kill(self._pid, signum)
                except ProcessLookupError:
                    pass
        except PermissionError:
            log.warning("Not allowed to signal process group %d", self._pid)

    def _read_stdout(self) -> None:
        data = self._process.readAllStandardOutput().data()
        if self._capture_stdout:
            self._stdout += data
        self._line_buffer += data
        *lines, rest = _LINE_BREAK.split(bytes(self._line_buffer))
        self._line_buffer = bytearray(rest)
        for line in lines:
            self._emit_line(line)

    def _emit_line(self, line: bytes) -> None:
        if line:
            self.stdout_line.emit(line.decode("utf-8", errors="replace"))

    def _read_stderr(self) -> None:
        self._stderr += self._process.readAllStandardError().data()
        del self._stderr[:-STDERR_TAIL_BYTES]

    def _on_error(self, error: QProcess.ProcessError) -> None:
        # Every other error is followed by QProcess.finished and handled there.
        if error == QProcess.ProcessError.FailedToStart:
            self._finish_not_started()

    def _finish_not_started(self) -> None:
        self._finish(ProcessResult(started=False, exit_code=-1, crashed=False))

    def _on_finished(self, exit_code: int, exit_status: QProcess.ExitStatus) -> None:
        self._kill_timer.stop()
        # The direct child has gone; anything it left running in its group
        # must not outlive it, whether it was cancelled, failed or succeeded.
        self._kill_group()
        self._read_stdout()
        self._read_stderr()
        self._emit_line(bytes(self._line_buffer))
        self._line_buffer.clear()
        self._finish(
            ProcessResult(
                started=True,
                exit_code=exit_code,
                crashed=exit_status == QProcess.ExitStatus.CrashExit,
                stdout=self._stdout.decode("utf-8", errors="replace"),
                stderr_tail=self._stderr.decode("utf-8", errors="replace"),
            )
        )

    def _finish(self, result: ProcessResult) -> None:
        if self._done:
            return
        self._done = True
        self.finished.emit(result)
