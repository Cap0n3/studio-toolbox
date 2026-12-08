"""Locating the external tools and building the environment they run in.

The app may be started from Finder or the Dock, where PATH lacks the Homebrew
directories, so discovery never relies on the inherited environment alone.
"""

from __future__ import annotations

import os
from collections.abc import Mapping, Sequence
from enum import Enum
from pathlib import Path


class Binary(Enum):
    """An external tool: (executable name, Homebrew formula that provides it)."""

    FFMPEG = ("ffmpeg", "ffmpeg")
    FFPROBE = ("ffprobe", "ffmpeg")
    YTDLP = ("yt-dlp", "yt-dlp")

    @property
    def executable(self) -> str:
        return self.value[0]

    @property
    def formula(self) -> str:
        return self.value[1]

    @property
    def install_command(self) -> str:
        return f"brew install {self.formula}"


SEARCH_DIRS: tuple[str, ...] = ("/opt/homebrew/bin", "/usr/local/bin")


def _is_executable_file(path: Path) -> bool:
    return path.is_file() and os.access(path, os.X_OK)


def locate(
    binary: Binary,
    override: Path | None = None,
    search_dirs: Sequence[str] = SEARCH_DIRS,
    path_env: str | None = None,
) -> Path | None:
    """Return the absolute path of `binary`, or None when it is not installed.

    Order: `override`, then `search_dirs`, then the directories of `path_env`
    (a PATH-style string) as a last resort. An override that is not an
    executable file is ignored rather than treated as an error, so a stale
    setting cannot hide a working Homebrew install.
    """
    candidates: list[Path] = []
    if override is not None:
        candidates.append(override)
    candidates.extend(Path(directory) / binary.executable for directory in search_dirs)
    if path_env:
        candidates.extend(
            Path(directory) / binary.executable
            for directory in path_env.split(os.pathsep)
            if directory
        )
    for candidate in candidates:
        if _is_executable_file(candidate):
            return candidate.absolute()
    return None


def child_environment(
    base: Mapping[str, str], search_dirs: Sequence[str] = SEARCH_DIRS
) -> dict[str, str]:
    """Return the environment for a child process.

    The search directories go to the front of PATH because yt-dlp finds its own
    helpers (deno, ffmpeg) through PATH. PYTHONUTF8 makes yt-dlp write UTF-8
    regardless of the locale the app was started with.
    """
    environment = dict(base)
    directories: list[str] = []
    for directory in (*search_dirs, *base.get("PATH", "").split(os.pathsep)):
        if directory and directory not in directories:
            directories.append(directory)
    environment["PATH"] = os.pathsep.join(directories)
    environment["PYTHONUTF8"] = "1"
    return environment
