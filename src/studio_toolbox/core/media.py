"""What ffprobe tells us about a source file."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class MediaInfo:
    duration_s: float | None
    format_name: str
    codec: str
    sample_rate: int | None
    channels: int | None
    bit_depth: int | None
    is_float: bool


class ProbeError(ValueError):
    """ffprobe output that does not describe a usable audio source.

    The message is a short reason that can be shown to the user.
    """


_FLOAT_SAMPLE_FORMATS = ("flt", "dbl")


def _positive_int(value: Any) -> int | None:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _positive_float(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    # ffprobe prints "N/A" for unknown durations; NaN fails the comparison too.
    return number if number > 0 else None


def parse_ffprobe_json(text: str) -> MediaInfo:
    """Parse the output of the command built by `ffmpeg.probe_args`.

    Describes the first audio stream. Raises ProbeError when the output is not
    valid ffprobe JSON or lists no audio stream.
    """
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ProbeError("The file could not be read.") from exc
    if not isinstance(data, dict):
        raise ProbeError("The file could not be read.")

    streams = data.get("streams")
    audio = next(
        (
            stream
            for stream in (streams if isinstance(streams, list) else [])
            if isinstance(stream, dict) and stream.get("codec_type") == "audio"
        ),
        None,
    )
    if audio is None:
        raise ProbeError("No audio was found in the file.")

    container = data.get("format")
    if not isinstance(container, dict):
        container = {}

    # The container duration is the most reliable; some streams report none.
    duration = _positive_float(container.get("duration")) or _positive_float(
        audio.get("duration")
    )
    sample_format = str(audio.get("sample_fmt") or "")
    # PCM reports bits_per_sample; FLAC and ALAC report bits_per_raw_sample.
    # Lossy codecs report neither, which leaves the depth unknown.
    bit_depth = _positive_int(audio.get("bits_per_raw_sample")) or _positive_int(
        audio.get("bits_per_sample")
    )
    return MediaInfo(
        duration_s=duration,
        format_name=str(container.get("format_name") or ""),
        codec=str(audio.get("codec_name") or ""),
        sample_rate=_positive_int(audio.get("sample_rate")),
        channels=_positive_int(audio.get("channels")),
        bit_depth=bit_depth,
        is_float=sample_format.startswith(_FLOAT_SAMPLE_FORMATS),
    )
