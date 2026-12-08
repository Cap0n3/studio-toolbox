import pytest

from studio_toolbox.core.formats import (
    DEFAULT_FORMAT,
    FORMATS,
    Quality,
    QualityKind,
    codec_args,
    format_by_id,
    resolve_bit_depth,
)
from studio_toolbox.core.media import MediaInfo


def media(bit_depth=None, is_float=False) -> MediaInfo:
    return MediaInfo(
        duration_s=1.0,
        format_name="wav",
        codec="pcm",
        sample_rate=48000,
        channels=2,
        bit_depth=bit_depth,
        is_float=is_float,
    )


def fmt(format_id):
    found = format_by_id(format_id)
    assert found is not None
    return found


def test_format_table():
    assert [f.id for f in FORMATS] == ["mp3", "m4a", "wav", "flac", "aiff"]
    assert [f.extension for f in FORMATS] == ["mp3", "m4a", "wav", "flac", "aiff"]
    assert DEFAULT_FORMAT.id == "mp3"
    assert fmt("mp3").default_bitrate == 320
    assert fmt("m4a").default_bitrate == 256
    for lossy in (fmt("mp3"), fmt("m4a")):
        assert lossy.quality_kind is QualityKind.BITRATE
        assert lossy.bitrates == (128, 192, 256, 320)
    for lossless in (fmt("wav"), fmt("flac"), fmt("aiff")):
        assert lossless.quality_kind is QualityKind.PCM
        assert lossless.bitrates == ()


def test_unknown_format_id():
    assert format_by_id("ogg") is None


@pytest.mark.parametrize(
    ("requested", "source", "expected"),
    [
        (None, media(bit_depth=24), 24),
        (None, media(bit_depth=16), 16),
        (None, media(bit_depth=8), 16),
        (None, media(bit_depth=32), 24),  # integer sources keep their depth up to 24
        (None, media(bit_depth=32, is_float=True), 16),
        (None, media(bit_depth=None, is_float=True), 16),  # lossy
        (None, media(bit_depth=None), 16),  # unknown
        (None, None, 16),
        (24, media(bit_depth=16), 24),
        (16, media(bit_depth=24), 16),
        (24, None, 24),
    ],
)
def test_resolve_bit_depth(requested, source, expected):
    assert resolve_bit_depth(requested, source) == expected


@pytest.mark.parametrize(
    ("format_id", "quality", "source", "expected"),
    [
        ("mp3", Quality(bitrate_kbps=192), None, ["-c:a", "libmp3lame", "-b:a", "192k"]),
        ("mp3", Quality(), None, ["-c:a", "libmp3lame", "-b:a", "320k"]),
        ("m4a", Quality(bitrate_kbps=128), None, ["-c:a", "aac", "-b:a", "128k"]),
        ("m4a", Quality(), None, ["-c:a", "aac", "-b:a", "256k"]),
        ("wav", Quality(), media(bit_depth=24), ["-c:a", "pcm_s24le"]),
        ("wav", Quality(), media(bit_depth=16), ["-c:a", "pcm_s16le"]),
        ("wav", Quality(bit_depth=16), media(bit_depth=24), ["-c:a", "pcm_s16le"]),
        (
            "wav",
            Quality(sample_rate=44100, bit_depth=24),
            media(bit_depth=16),
            ["-c:a", "pcm_s24le", "-ar", "44100"],
        ),
        ("aiff", Quality(), media(bit_depth=24), ["-c:a", "pcm_s24be", "-write_id3v2", "1"]),
        (
            "aiff",
            Quality(sample_rate=48000),
            None,
            ["-c:a", "pcm_s16be", "-write_id3v2", "1", "-ar", "48000"],
        ),
        ("flac", Quality(), media(bit_depth=16), ["-c:a", "flac", "-sample_fmt", "s16"]),
        (
            "flac",
            Quality(),
            media(bit_depth=24),
            ["-c:a", "flac", "-sample_fmt", "s32", "-bits_per_raw_sample", "24"],
        ),
        (
            "flac",
            Quality(sample_rate=44100, bit_depth=16),
            media(bit_depth=24),
            ["-c:a", "flac", "-sample_fmt", "s16", "-ar", "44100"],
        ),
        # Extraction: lossy source, no quality controls -> 16-bit, source sample rate.
        ("flac", Quality(), media(is_float=True), ["-c:a", "flac", "-sample_fmt", "s16"]),
    ],
)
def test_codec_args(format_id, quality, source, expected):
    assert codec_args(fmt(format_id), quality, source) == expected


def test_bitrate_formats_ignore_pcm_settings():
    quality = Quality(bitrate_kbps=256, sample_rate=44100, bit_depth=24)
    assert codec_args(fmt("mp3"), quality, media(24)) == ["-c:a", "libmp3lame", "-b:a", "256k"]
