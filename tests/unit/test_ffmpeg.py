from pathlib import Path

import pytest

from studio_toolbox.core.ffmpeg import (
    convert_args,
    ffmetadata_text,
    parse_progress_line,
    probe_args,
    progress_fraction,
)
from studio_toolbox.core.formats import Quality, format_by_id
from studio_toolbox.core.media import MediaInfo

SOURCE_24BIT = MediaInfo(
    duration_s=2.0,
    format_name="wav",
    codec="pcm_s24le",
    sample_rate=48000,
    channels=2,
    bit_depth=24,
    is_float=False,
)

COMMON_HEAD = [
    "-nostdin",
    "-hide_banner",
    "-n",
    "-loglevel", "error",
    "-nostats",
    "-progress", "pipe:1",
    "-stats_period", "0.25",
]  # fmt: skip
COMMON_MAPPING = ["-map", "0:a:0", "-vn", "-map_metadata", "0"]


def test_probe_args():
    assert probe_args(Path("/music/take 1.wav")) == [
        "-v", "error",
        "-print_format", "json",
        "-show_format",
        "-show_streams",
        "-select_streams", "a",
        "/music/take 1.wav",
    ]  # fmt: skip


def test_probe_args_rejects_relative_path():
    with pytest.raises(ValueError):
        probe_args(Path("-dangerous.wav"))


@pytest.mark.parametrize(
    ("format_id", "quality", "codec"),
    [
        ("mp3", Quality(bitrate_kbps=192), ["-c:a", "libmp3lame", "-b:a", "192k"]),
        ("m4a", Quality(bitrate_kbps=256), ["-c:a", "aac", "-b:a", "256k"]),
        ("wav", Quality(), ["-c:a", "pcm_s24le"]),
        ("flac", Quality(), ["-c:a", "flac", "-sample_fmt", "s32", "-bits_per_raw_sample", "24"]),
        ("aiff", Quality(bit_depth=16), ["-c:a", "pcm_s16be", "-write_id3v2", "1"]),
    ],
)
def test_convert_args_for_each_format(format_id, quality, codec):
    fmt = format_by_id(format_id)
    output = Path(f"/out/.take1.1a2b3c4d.partial.{fmt.extension}")
    args = convert_args(Path("/music/take1.wav"), output, fmt, quality, SOURCE_24BIT)
    assert args == [*COMMON_HEAD, "-i", "/music/take1.wav", *COMMON_MAPPING, *codec, str(output)]


def test_convert_args_with_a_metadata_file_takes_tags_from_it_alone():
    fmt = format_by_id("mp3")
    args = convert_args(
        Path("/tmp/work/source.webm"),
        Path("/out/.x.partial.mp3"),
        fmt,
        Quality(bitrate_kbps=320),
        None,
        metadata_file=Path("/tmp/work/tags.txt"),
    )
    assert args == [
        *COMMON_HEAD,
        "-i", "/tmp/work/source.webm",
        "-f", "ffmetadata", "-i", "/tmp/work/tags.txt",
        "-map", "0:a:0", "-vn", "-map_metadata", "1",
        "-c:a", "libmp3lame", "-b:a", "320k",
        "/out/.x.partial.mp3",
    ]  # fmt: skip
    assert "-metadata" not in args  # free text never travels as an argument
    assert args.count("-map_metadata") == 1


def test_convert_args_rejects_a_relative_metadata_file():
    with pytest.raises(ValueError):
        convert_args(
            Path("/in/x.wav"), Path("/out/x.mp3"), format_by_id("mp3"), Quality(), None,
            metadata_file=Path("tags.txt"),
        )  # fmt: skip


def test_ffmetadata_text():
    assert ffmetadata_text({"title": "Plain", "artist": "Zoë"}) == (
        ";FFMETADATA1\ntitle=Plain\nartist=Zoë\n"
    )
    assert ffmetadata_text({}) == ";FFMETADATA1\n"


def test_ffmetadata_text_escapes_special_characters_in_values():
    text = ffmetadata_text({"title": "a = b; c # d \\ e\nsecond line"})
    assert text == ";FFMETADATA1\ntitle=a \\= b\\; c \\# d \\\\ e\\\nsecond line\n"


def test_ffmetadata_text_keeps_unicode_as_given():
    title = "Café 한글 Ångström"
    assert f"title={title}\n" in ffmetadata_text({"title": title})


@pytest.mark.parametrize(
    ("source", "output"),
    [(Path("relative.wav"), Path("/out/x.mp3")), (Path("/in/x.wav"), Path("-o.mp3"))],
)
def test_convert_args_rejects_relative_paths(source, output):
    with pytest.raises(ValueError):
        convert_args(source, output, format_by_id("mp3"), Quality(), None)


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("out_time_us=2000000", 2.0),
        ("out_time_us=432979", 0.432979),
        ("out_time_us=0", 0.0),
        ("out_time_us=-9223372036854775808", 0.0),  # seen before the first packet
        ("out_time_us=N/A", None),
        ("out_time_ms=2000000", None),  # microseconds despite the name; not used
        ("out_time=00:00:02.000000", None),
        ("progress=continue", None),
        ("bitrate= 198.5kbits/s", None),
        ("", None),
        ("garbage", None),
    ],
)
def test_parse_progress_line(line, expected):
    assert parse_progress_line(line) == expected


def test_parse_progress_against_captured_output(fixture_text):
    lines = fixture_text("ffmpeg/progress_mp3.txt").splitlines()
    positions = [p for p in map(parse_progress_line, lines) if p is not None]
    assert len(positions) == sum(line.startswith("progress=") for line in lines)
    assert positions == sorted(positions)
    assert positions[-1] == pytest.approx(30.0, abs=0.1)  # the source is 30 s long
    fractions = [progress_fraction(p, 30.0) for p in positions]
    assert all(0.0 <= f <= 1.0 for f in fractions)
    assert fractions[-1] == pytest.approx(1.0, abs=0.01)


@pytest.mark.parametrize(
    ("position", "duration", "expected"),
    [
        (1.0, 4.0, 0.25),
        (5.0, 4.0, 1.0),  # encoder padding can overshoot the probed duration
        (-1.0, 4.0, 0.0),
        (1.0, None, None),
        (1.0, 0.0, None),
    ],
)
def test_progress_fraction(position, duration, expected):
    assert progress_fraction(position, duration) == expected
