"""Argument lists for yt-dlp and parsers for what it prints."""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path

# Marks our progress lines among everything else yt-dlp writes to stdout.
PROGRESS_PREFIX = "STB "
_PROGRESS_TEMPLATE = (
    f"download:{PROGRESS_PREFIX}"
    "%(progress.{status,downloaded_bytes,total_bytes,total_bytes_estimate})j"
)
DOWNLOAD_NAME = "source"  # the download is saved as source.<ext> in the work directory


def _absolute(path: Path) -> str:
    if not path.is_absolute():
        raise ValueError(f"Path must be absolute: {path}")
    return str(path)


def _common_args(ffmpeg_dir: Path, extra_args: Sequence[str]) -> list[str]:
    return [
        "--ignore-config",  # the user's own yt-dlp configuration must not change what the app does
        "--color", "never",
        "--ffmpeg-location", _absolute(ffmpeg_dir),
        *extra_args,
    ]  # fmt: skip


def lookup_args(url_file: Path, ffmpeg_dir: Path, extra_args: Sequence[str] = ()) -> list[str]:
    """Describe what is at the URL as one JSON object on stdout, downloading nothing.

    The URL is read from `url_file` (one line, UTF-8), never given as an
    argument: QProcess would decompose its Unicode, and a file cannot be
    mistaken for an option.
    """
    return [
        *_common_args(ffmpeg_dir, extra_args),
        "--dump-single-json",
        "--flat-playlist",  # a playlist is recognised without visiting its videos
        "--no-playlist",  # a video inside a playlist counts as that video
        "-a", _absolute(url_file),
    ]  # fmt: skip


def download_args(
    info_file: Path, work_dir: Path, ffmpeg_dir: Path, extra_args: Sequence[str] = ()
) -> list[str]:
    """Download the best audio of the video described by `info_file` (the lookup's JSON)."""
    return [
        *_common_args(ffmpeg_dir, extra_args),
        "--load-info-json", _absolute(info_file),  # no second visit to the site's page
        "-f", "bestaudio/best",
        "-P", _absolute(work_dir),
        "-o", f"{DOWNLOAD_NAME}.%(ext)s",
        "--newline",
        "--progress",
        "--progress-delta", "0.25",
        "--progress-template", _PROGRESS_TEMPLATE,
    ]  # fmt: skip


class YtdlpOutputError(ValueError):
    """yt-dlp printed something this module does not understand."""


@dataclass(frozen=True)
class VideoInfo:
    is_playlist: bool
    title: str
    duration_s: float | None
    uploader: str | None


def _text(value: object) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def parse_lookup(stdout: str) -> VideoInfo:
    """Parse the JSON printed by the lookup command."""
    try:
        data = json.loads(stdout)
    except json.JSONDecodeError as exc:
        raise YtdlpOutputError("The lookup did not return valid JSON.") from exc
    if not isinstance(data, dict):
        raise YtdlpOutputError("The lookup did not return a description of a video.")
    duration = data.get("duration")
    is_number = isinstance(duration, (int, float)) and not isinstance(duration, bool)
    return VideoInfo(
        is_playlist=data.get("_type") == "playlist",
        title=_text(data.get("title")) or _text(data.get("id")) or "",
        duration_s=float(duration) if is_number and duration > 0 else None,
        uploader=_text(data.get("uploader")) or _text(data.get("channel")),
    )


@dataclass(frozen=True)
class DownloadProgress:
    fraction: float | None  # None: the total size is unknown


def parse_download_line(line: str) -> DownloadProgress | None:
    """Parse one stdout line of the download command; None for anything but our progress lines."""
    if not line.startswith(PROGRESS_PREFIX):
        return None
    try:
        data = json.loads(line[len(PROGRESS_PREFIX) :])
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None
    done = data.get("downloaded_bytes")
    total = data.get("total_bytes") or data.get("total_bytes_estimate")
    if not isinstance(done, (int, float)) or not isinstance(total, (int, float)) or total <= 0:
        return DownloadProgress(None)
    return DownloadProgress(min(max(done / total, 0.0), 1.0))


_VERSION_DATE = re.compile(r"(\d{4})\.(\d{1,2})\.(\d{1,2})")


def version_age_days(version: str | None, today: date) -> int | None:
    """Days since the release date in a yt-dlp version such as "2026.08.19".

    None when the version carries no usable date.
    """
    match = _VERSION_DATE.search(version or "")
    if match is None:
        return None
    try:
        released = date(*(int(part) for part in match.groups()))
    except ValueError:
        return None
    return (today - released).days
