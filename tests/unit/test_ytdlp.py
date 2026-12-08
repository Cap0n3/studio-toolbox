import json
from datetime import date
from pathlib import Path

import pytest

from studio_toolbox.core.ytdlp import (
    DownloadProgress,
    VideoInfo,
    YtdlpOutputError,
    download_args,
    lookup_args,
    parse_download_line,
    parse_lookup,
    version_age_days,
)

FFMPEG_DIR = Path("/opt/homebrew/bin")
COMMON = ["--ignore-config", "--color", "never", "--ffmpeg-location", "/opt/homebrew/bin"]


def test_lookup_args():
    assert lookup_args(Path("/tmp/work/url.txt"), FFMPEG_DIR) == [
        *COMMON,
        "--dump-single-json",
        "--flat-playlist",
        "--no-playlist",
        "-a", "/tmp/work/url.txt",
    ]  # fmt: skip


def test_download_args():
    assert download_args(Path("/tmp/work/info.json"), Path("/tmp/work"), FFMPEG_DIR) == [
        *COMMON,
        "--load-info-json", "/tmp/work/info.json",
        "-f", "bestaudio/best",
        "-P", "/tmp/work",
        "-o", "source.%(ext)s",
        "--newline",
        "--progress",
        "--progress-delta", "0.25",
        "--progress-template",
        "download:STB %(progress.{status,downloaded_bytes,total_bytes,total_bytes_estimate})j",
    ]  # fmt: skip


def test_extra_args_follow_the_common_options():
    extra = ("--enable-file-urls",)
    assert lookup_args(Path("/w/url.txt"), FFMPEG_DIR, extra)[:6] == [*COMMON, "--enable-file-urls"]
    assert download_args(Path("/w/i.json"), Path("/w"), FFMPEG_DIR, extra)[5] == "--enable-file-urls"


def test_neither_command_suppresses_warnings_or_takes_a_url_argument():
    for args in (
        lookup_args(Path("/w/url.txt"), FFMPEG_DIR),
        download_args(Path("/w/i.json"), Path("/w"), FFMPEG_DIR),
    ):
        assert "--no-warnings" not in args
        assert not any(arg.startswith(("http", "file:")) for arg in args)


@pytest.mark.parametrize(
    "call",
    [
        lambda: lookup_args(Path("url.txt"), FFMPEG_DIR),
        lambda: lookup_args(Path("/w/url.txt"), Path("bin")),
        lambda: download_args(Path("info.json"), Path("/w"), FFMPEG_DIR),
        lambda: download_args(Path("/w/info.json"), Path("w"), FFMPEG_DIR),
    ],
)
def test_relative_paths_are_rejected(call):
    with pytest.raises(ValueError):
        call()


def test_parse_lookup_of_a_real_video(fixture_text):
    assert parse_lookup(fixture_text("ytdlp/lookup_video.json")) == VideoInfo(
        is_playlist=False,
        title="Big Buck Bunny 60fps 4K - Official Blender Foundation Short Film",
        duration_s=635.0,
        uploader="Blender",
    )


def test_parse_lookup_of_a_real_channel(fixture_text):
    info = parse_lookup(fixture_text("ytdlp/lookup_playlist.json"))
    assert info.is_playlist is True
    assert info.duration_s is None


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        ({"title": "T"}, VideoInfo(False, "T", None, None)),  # generic extractor: no _type
        ({"title": " ", "id": "abc123"}, VideoInfo(False, "abc123", None, None)),
        ({}, VideoInfo(False, "", None, None)),
        ({"title": "T", "duration": "N/A", "uploader": 5}, VideoInfo(False, "T", None, None)),
        ({"title": "T", "duration": 0}, VideoInfo(False, "T", None, None)),
        ({"title": "T", "duration": 12.5, "channel": "Ch"}, VideoInfo(False, "T", 12.5, "Ch")),
        (
            {"title": "T", "uploader": "Up", "channel": "Ch"},
            VideoInfo(False, "T", None, "Up"),
        ),
        ({"title": "Café 한글"}, VideoInfo(False, "Café 한글", None, None)),
    ],
)
def test_parse_lookup_tolerates_missing_and_odd_fields(data, expected):
    assert parse_lookup(json.dumps(data)) == expected


@pytest.mark.parametrize("stdout", ["", "null", "not json", "[1, 2]"])
def test_parse_lookup_rejects_unusable_output(stdout):
    with pytest.raises(YtdlpOutputError):
        parse_lookup(stdout)


def test_parse_download_lines_from_a_real_download(fixture_text):
    lines = fixture_text("ytdlp/download_progress.txt").splitlines()
    parsed = [parse_download_line(line) for line in lines]
    assert parsed[:2] == [None, None]  # "[info] ..." and "[download] Destination: ..."
    progress = [p for p in parsed if p is not None]
    assert len(progress) == 2
    assert progress[0].fraction == pytest.approx(1024 / 10206682)
    assert progress[-1] == DownloadProgress(1.0)


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ('STB {"status": "downloading", "downloaded_bytes": 50, "total_bytes": 200}', 0.25),
        (
            'STB {"status": "downloading", "downloaded_bytes": 50, "total_bytes_estimate": 100.0}',
            0.5,
        ),
        (
            'STB {"status": "downloading", "downloaded_bytes": 50, "total_bytes": null, '
            '"total_bytes_estimate": 100}',
            0.5,
        ),
        ('STB {"status": "downloading", "downloaded_bytes": 300, "total_bytes": 200}', 1.0),
        ('STB {"status": "downloading", "downloaded_bytes": 50}', None),  # size unknown
        ('STB {"status": "downloading", "downloaded_bytes": 50, "total_bytes": 0}', None),
        ('STB {"status": "downloading"}', None),
    ],
)
def test_parse_download_line(line, expected):
    assert parse_download_line(line) == DownloadProgress(expected)


@pytest.mark.parametrize(
    "line", ["", "[download] 50% of 10MiB", "STB not json", "STB [1]", ' STB {"a": 1}']
)
def test_other_lines_are_not_progress(line):
    assert parse_download_line(line) is None


@pytest.mark.parametrize(
    ("version", "expected"),
    [
        ("2026.08.19", 111),
        ("2026.12.08", 0),
        ("2026.08.19.232846", 111),  # nightly builds append a time
        ("yt-dlp 2026.8.9", 121),
        ("2026.12.25", -17),
        ("", None),
        (None, None),
        ("stable", None),
        ("2026.13.45", None),
    ],
)
def test_version_age_days(version, expected):
    assert version_age_days(version, date(2026, 12, 8)) == expected
