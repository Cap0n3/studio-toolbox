"""Persistent preferences: one QSettings group as a plain mapping."""

from __future__ import annotations

from collections.abc import Mapping

from PySide6.QtCore import QSettings


class SettingsStore:
    """Reads and writes the keys under one group, for example `tools/convert`.

    Only strings and integers are stored. What comes back depends on the
    backend: the INI format returns every value as a string, so callers (each
    tool's `prefs.py`) must coerce and validate what they read.
    """

    def __init__(self, group: str, settings: QSettings | None = None) -> None:
        self._group = group.strip("/")
        # Without an explicit QSettings, the application identity set in
        # __main__ decides where preferences are stored.
        self._settings = settings if settings is not None else QSettings()

    def read(self) -> dict[str, str | int]:
        """Return every key under the group; nested keys keep their slashes."""
        self._settings.beginGroup(self._group)
        try:
            values = {key: self._settings.value(key) for key in self._settings.allKeys()}
        finally:
            self._settings.endGroup()
        return {key: value for key, value in values.items() if isinstance(value, (str, int))}

    def write(self, values: Mapping[str, str | int]) -> None:
        """Set the given keys, leaving other keys of the group untouched."""
        for key, value in values.items():
            if isinstance(value, bool) or not isinstance(value, (str, int)):
                raise TypeError(f"Setting {key!r} must be a string or an integer, got {value!r}")
        self._settings.beginGroup(self._group)
        try:
            for key, value in values.items():
                self._settings.setValue(key, value)
        finally:
            self._settings.endGroup()
        self._settings.sync()
