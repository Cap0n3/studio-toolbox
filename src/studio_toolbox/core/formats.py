"""The output formats and their quality settings.

One table drives both the views (which controls to show) and the command
builders (which codec options to pass). Adding a format is one row here and
one branch in `codec_args`.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, auto

from studio_toolbox.core.media import MediaInfo


class QualityKind(Enum):
    BITRATE = auto()  # lossy: the user picks a bitrate
    PCM = auto()  # lossless: the user picks sample rate and bit depth


@dataclass(frozen=True)
class OutputFormat:
    id: str  # stable; stored in settings
    label: str
    extension: str  # without the dot
    quality_kind: QualityKind
    bitrates: tuple[int, ...] = ()  # kbps
    default_bitrate: int | None = None


@dataclass(frozen=True)
class Quality:
    """The user's quality choice. None means "same as source" for the PCM
    fields and "the format's default" for the bitrate."""

    bitrate_kbps: int | None = None
    sample_rate: int | None = None
    bit_depth: int | None = None


_BITRATES = (128, 192, 256, 320)

FORMATS: tuple[OutputFormat, ...] = (
    OutputFormat("mp3", "MP3", "mp3", QualityKind.BITRATE, _BITRATES, 320),
    OutputFormat("m4a", "M4A (AAC)", "m4a", QualityKind.BITRATE, _BITRATES, 256),
    OutputFormat("wav", "WAV", "wav", QualityKind.PCM),
    OutputFormat("flac", "FLAC", "flac", QualityKind.PCM),
    OutputFormat("aiff", "AIFF", "aiff", QualityKind.PCM),
)
DEFAULT_FORMAT: OutputFormat = FORMATS[0]

# The explicit choices offered next to "Same as source".
SAMPLE_RATES: tuple[int, ...] = (44100, 48000)
BIT_DEPTHS: tuple[int, ...] = (16, 24)


def format_by_id(format_id: str) -> OutputFormat | None:
    return next((fmt for fmt in FORMATS if fmt.id == format_id), None)


def default_quality(fmt: OutputFormat) -> Quality:
    if fmt.quality_kind is QualityKind.BITRATE:
        return Quality(bitrate_kbps=fmt.default_bitrate)
    return Quality()


def resolve_bit_depth(requested: int | None, source: MediaInfo | None) -> int:
    """Return the output bit depth, resolving "same as source" (None).

    ffmpeg's own default is 16-bit whatever the source, so the depth is always
    chosen here. An integer source keeps its depth up to 24-bit; a lossy, float
    or unknown source has no integer depth to keep and gives 16-bit.
    """
    if requested is not None:
        return requested
    if source is None or source.is_float or source.bit_depth is None:
        return 16
    return 24 if source.bit_depth > 16 else 16


def codec_args(fmt: OutputFormat, quality: Quality, source: MediaInfo | None) -> list[str]:
    """Return the ffmpeg output options that select codec and quality."""
    if fmt.quality_kind is QualityKind.BITRATE:
        bitrate = quality.bitrate_kbps or fmt.default_bitrate
        encoder = {"mp3": "libmp3lame", "m4a": "aac"}[fmt.id]
        return ["-c:a", encoder, "-b:a", f"{bitrate}k"]

    depth = resolve_bit_depth(quality.bit_depth, source)
    if fmt.id == "wav":
        args = ["-c:a", f"pcm_s{depth}le"]
    elif fmt.id == "aiff":
        # Without an ID3 chunk AIFF keeps only the title; artist and album are lost.
        args = ["-c:a", f"pcm_s{depth}be", "-write_id3v2", "1"]
    elif fmt.id == "flac":
        if depth == 16:
            args = ["-c:a", "flac", "-sample_fmt", "s16"]
        else:
            # The FLAC encoder takes 24-bit audio as 32-bit samples plus a declared depth.
            args = ["-c:a", "flac", "-sample_fmt", "s32", "-bits_per_raw_sample", str(depth)]
    else:
        raise ValueError(f"No codec options defined for format {fmt.id!r}")
    if quality.sample_rate is not None:
        args += ["-ar", str(quality.sample_rate)]
    return args
