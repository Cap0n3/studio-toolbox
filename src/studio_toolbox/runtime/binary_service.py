"""The current status of the external tools, re-checkable while the app runs."""

from __future__ import annotations

import os
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from studio_toolbox.core.binaries import SEARCH_DIRS, Binary, child_environment, locate
from studio_toolbox.core.jobs import ProcessResult
from studio_toolbox.runtime.process import ProcessRunner
from studio_toolbox.runtime.settings import SettingsStore

_VERSION_ARGS: dict[Binary, tuple[str, ...]] = {
    Binary.FFMPEG: ("-version",),
    Binary.FFPROBE: ("-version",),
    Binary.YTDLP: ("--version",),
}


@dataclass(frozen=True)
class BinaryStatus:
    path: Path | None  # None: not installed
    version: str | None  # first line of the tool's version output, once known


class BinaryService(QObject):
    """Where each tool is, and which version, as last checked.

    A missing tool is a state, not an error: `status(binary).path is None`.
    """

    changed = Signal()

    def __init__(
        self,
        overrides: SettingsStore | None = None,
        search_dirs: Sequence[str] = SEARCH_DIRS,
        path_env: str | None = None,
        parent: QObject | None = None,
    ) -> None:
        """`overrides` is the `binaries` settings group (keys `<name>/path`).

        `path_env` is the PATH-style last resort; None means the inherited
        PATH and "" means none.
        """
        super().__init__(parent)
        self._overrides = overrides
        self._search_dirs = tuple(search_dirs)
        self._path_env = os.environ.get("PATH", "") if path_env is None else path_env
        self._statuses = {binary: BinaryStatus(None, None) for binary in Binary}
        self._version_probes: dict[Binary, ProcessRunner] = {}
        self.refresh_paths()

    def status(self, binary: Binary) -> BinaryStatus:
        return self._statuses[binary]

    def missing(self, required: Iterable[Binary]) -> list[Binary]:
        return [binary for binary in required if self._statuses[binary].path is None]

    def refresh_paths(self) -> None:
        """Look for every tool again. Synchronous and fast (file-system checks)."""
        overrides = self._overrides.read() if self._overrides is not None else {}
        changed = False
        for binary in Binary:
            override = overrides.get(f"{binary.executable}/path")
            path = locate(
                binary,
                Path(override) if isinstance(override, str) and override else None,
                self._search_dirs,
                self._path_env,
            )
            if path != self._statuses[binary].path:
                # A different executable: the version known so far is not its version.
                self._statuses[binary] = BinaryStatus(path, None)
                changed = True
        if changed:
            self.changed.emit()

    def refresh(self) -> None:
        """`refresh_paths`, then fetch version strings in the background."""
        self.refresh_paths()
        self.shutdown()
        for binary, status in self._statuses.items():
            if status.path is None:
                continue
            probe = ProcessRunner(
                status.path,
                _VERSION_ARGS[binary],
                child_environment(os.environ, self._search_dirs),
                capture_stdout=True,
                parent=self,
            )
            self._version_probes[binary] = probe
            # Connect the bound method itself, not a lambda or partial around
            # it: those keep this object alive from inside the probe, and PySide
            # crashes when deleting the probe then drops the last reference to
            # its own parent.
            probe.finished.connect(self._on_version)
            probe.start()

    def shutdown(self) -> None:
        """Stop version checks that are still running. Synchronous."""
        probes = list(self._version_probes.values())
        self._version_probes.clear()  # their results are no longer wanted
        for probe in probes:
            probe.kill_and_wait()
            probe.deleteLater()

    def _on_version(self, result: ProcessResult) -> None:
        probe = self.sender()
        binary = next((b for b, p in self._version_probes.items() if p is probe), None)
        if binary is None:
            return  # superseded by a newer refresh, or shut down
        del self._version_probes[binary]
        probe.deleteLater()
        status = self._statuses[binary]
        if not result.ok or status.path is None:
            return
        version = next((line.strip() for line in result.stdout.splitlines() if line.strip()), None)
        if version != status.version:
            self._statuses[binary] = BinaryStatus(status.path, version)
            self.changed.emit()
