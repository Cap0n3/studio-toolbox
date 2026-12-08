"""Reading values that came back from the settings store, tolerantly. Qt-free.

Shared by each tool's `prefs.py`: stored values may have the wrong type (the
INI backend returns integers as strings) or describe things that have gone.
"""

from __future__ import annotations

from pathlib import Path


def coerce_int(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        try:
            return int(value.strip())
        except ValueError:
            return None
    return None


def existing_folder(value: object) -> Path | None:
    """The stored value as a folder, if it is an absolute path to one that exists."""
    if not isinstance(value, str) or not value:
        return None
    path = Path(value)
    return path if path.is_absolute() and path.is_dir() else None
