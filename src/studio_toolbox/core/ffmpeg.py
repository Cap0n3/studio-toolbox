"""Argument lists for ffprobe and ffmpeg, and the ffmpeg progress parser."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from studio_toolbox.core.formats import OutputFormat, Quality, codec_args
from studio_toolbox.core.media import MediaInfo


def _absolute(path: Path) -> str:
    # A relative name beginning with "-" would be read as an option.
    if not path.is_absolute():
        raise ValueError(f"Path must be absolute: {path}")
    return str(path)


def probe_args(source: Path) -> list[str]:
    """ffprobe arguments that describe the audio streams of `source` as JSON."""
    return [
        "-v", "error",
        "-print_format", "json",
        "-show_format",
        "-show_streams",
        "-select_streams", "a",
        _absolute(source),
    ]  # fmt: skip


_FFMETADATA_SPECIAL = str.maketrans(
    {"\\": "\\\\", "=": "\\=", ";": "\\;", "#": "\\#", "\n": "\\\n"}
)


def ffmetadata_text(tags: Mapping[str, str]) -> str:
    """The content of an ffmetadata file holding `tags`; write it as UTF-8.

    Free text reaches ffmpeg this way and not as `-metadata` arguments because
    QProcess decomposes the Unicode of arguments on macOS, which would be
    written into the user's files.
    """
    lines = [";FFMETADATA1"]
    for key, value in tags.items():
        lines.append(f"{key.translate(_FFMETADATA_SPECIAL)}={value.translate(_FFMETADATA_SPECIAL)}")
    return "\n".join(lines) + "\n"


def convert_args(
    source: Path,
    output: Path,
    fmt: OutputFormat,
    quality: Quality,
    media: MediaInfo | None,
    metadata_file: Path | None = None,
) -> list[str]:
    """ffmpeg arguments that convert the first audio stream of `source` to `output`.

    Progress goes to stdout as key=value lines (see `parse_progress_line`), so
    stderr carries only real errors. Tags are carried over from the source,
    unless `metadata_file` (see `ffmetadata_text`) is given: then the tags are
    exactly the ones in that file.
    """
    args = [
        "-nostdin",
        "-hide_banner",
        "-n",  # never overwrite: the output is a fresh partial file
        "-loglevel", "error",
        "-nostats",
        "-progress", "pipe:1",
        "-stats_period", "0.25",
        "-i", _absolute(source),
    ]  # fmt: skip
    if metadata_file is not None:
        args += ["-f", "ffmetadata", "-i", _absolute(metadata_file)]
    args += [
        "-map", "0:a:0",  # first audio stream only
        "-vn",  # drops embedded cover art, which ffmpeg treats as video
        # One source of tags, never both: ffmpeg would keep whichever it saw first.
        "-map_metadata", "1" if metadata_file is not None else "0",
    ]  # fmt: skip
    args += codec_args(fmt, quality, media)
    args.append(_absolute(output))
    return args


def parse_progress_line(line: str) -> float | None:
    """Return the output position in seconds from one `-progress` line.

    Only `out_time_us` lines carry it; every other line, and the "N/A" value
    ffmpeg prints before the first packet, gives None. (`out_time_ms` holds
    microseconds despite its name and is deliberately not used.)
    """
    key, separator, value = line.partition("=")
    if not separator or key.strip() != "out_time_us":
        return None
    try:
        microseconds = int(value.strip())
    except ValueError:
        return None
    return max(microseconds, 0) / 1_000_000


def progress_fraction(position_s: float, duration_s: float | None) -> float | None:
    """Return progress in 0..1, or None (indeterminate) when the duration is unknown."""
    if duration_s is None or duration_s <= 0:
        return None
    return min(max(position_s / duration_s, 0.0), 1.0)
