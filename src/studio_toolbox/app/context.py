"""The services the shell hands to every tool view."""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QSettings

from studio_toolbox.runtime.binary_service import BinaryService
from studio_toolbox.runtime.job_runner import JobRunner
from studio_toolbox.runtime.settings import SettingsStore


@dataclass(frozen=True)
class AppContext:
    binaries: BinaryService
    jobs: JobRunner  # the single app-wide runner: one job at a time
    # None: the store selected by the application identity. Tests pass a file.
    settings: QSettings | None = None

    def settings_for(self, tool_id: str) -> SettingsStore:
        return SettingsStore(f"tools/{tool_id}", self.settings)

    def app_settings(self) -> SettingsStore:
        return SettingsStore("app", self.settings)
