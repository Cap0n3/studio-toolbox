"""Extraction against the real yt-dlp and ffmpeg, offline: the "site" is a local file:// URL.

Run with: uv run pytest -m integration
"""

import dataclasses
import os
import subprocess
import tempfile
import time
import unicodedata
from pathlib import Path

import pytest
from PySide6.QtCore import QSettings

from studio_toolbox.app.context import AppContext
from studio_toolbox.core.binaries import Binary, child_environment, locate
from studio_toolbox.core.ffmpeg import convert_args, ffmetadata_text
from studio_toolbox.core.formats import FORMATS, Quality, format_by_id
from studio_toolbox.core.jobs import (
    ItemFinished,
    ItemInfo,
    ItemStarted,
    ItemStatus,
    JobOutcome,
    Progress,
    Stage,
    StageChanged,
)
from studio_toolbox.runtime.binary_service import BinaryService
from studio_toolbox.runtime.job_runner import JobRunner
from studio_toolbox.runtime.process import ProcessRunner
from studio_toolbox.tools.extract import view as view_module
from studio_toolbox.tools.extract.pipeline import ExtractRequest, extract_audio
from studio_toolbox.tools.extract.prefs import ExtractPrefs
from studio_toolbox.tools.extract.view import ExtractView

PATH = os.environ.get("PATH")
FFMPEG = locate(Binary.FFMPEG, path_env=PATH)
FFPROBE = locate(Binary.FFPROBE, path_env=PATH)
YTDLP = locate(Binary.YTDLP, path_env=PATH)

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        FFMPEG is None or FFPROBE is None or YTDLP is None,
        reason="ffmpeg, ffprobe and yt-dlp are not all installed",
    ),
]

FILE_URLS = ("--enable-file-urls",)
TITLE = "Café 한글"  # composed (NFC), as a site would report it


def ffmpeg(*args: str) -> None:
    result = subprocess.run(
        [str(FFMPEG), "-hide_banner", "-loglevel", "error", "-nostdin", *args],
        capture_output=True, text=True, env=child_environment(os.environ), timeout=120,
    )  # fmt: skip
    assert result.returncode == 0, result.stderr


def probe(path: Path) -> dict:
    result = subprocess.run(
        [str(FFPROBE), "-v", "error", "-of", "default=nw=1", "-show_entries",
         "stream=codec_name,codec_type,sample_rate,bits_per_raw_sample,bits_per_sample,bit_rate"
         ":format=duration:format_tags", str(path)],
        capture_output=True, text=True, timeout=60,
    )  # fmt: skip
    assert result.returncode == 0, result.stderr
    return dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)


def bit_depth(info: dict) -> int:
    for key in ("bits_per_raw_sample", "bits_per_sample"):  # FLAC reports the first, PCM the second
        if info.get(key, "N/A").isdigit() and int(info[key]) > 0:
            return int(info[key])
    return 0


def tool_processes_using(*folders: Path) -> list[str]:
    listing = subprocess.run(["ps", "-axo", "pid=,command="], capture_output=True, text=True)
    return [
        line
        for line in listing.stdout.splitlines()
        if any(str(folder) in line for folder in folders)
    ]


def names(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.iterdir())  # includes hidden files


@pytest.fixture
def temp_root(tmp_path, monkeypatch):
    """Where the pipeline creates its work directory, so tests can see it go."""
    root = tmp_path / "system-temp"
    root.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(root))
    return root


@pytest.fixture
def out(tmp_path):
    folder = tmp_path / "out"
    folder.mkdir()
    return folder


@pytest.fixture(scope="module")
def site(tmp_path_factory) -> Path:
    """A folder of "online videos", addressed with file:// URLs."""
    folder = tmp_path_factory.mktemp("site")
    # A video with a stereo AAC track; the site's own tags must not win over ours.
    ffmpeg(
        "-f", "lavfi", "-i", "sine=frequency=440:duration=3:sample_rate=44100",
        "-f", "lavfi", "-i", "color=c=black:s=64x64:d=3",
        "-c:a", "aac", "-ac", "2", "-c:v", "mpeg4", "-shortest",
        "-metadata", "title=Title Embedded By The Site", "-metadata", "comment=junk",
        str(folder / f"{TITLE}.mp4"),
    )  # fmt: skip
    # Three hours of silence: tiny, but still converting when a test cancels.
    ffmpeg("-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo", "-t", "10800", "-c:a", "flac",
           str(folder / "long.flac"))  # fmt: skip
    return folder


@pytest.fixture
def video_url(site) -> str:
    return (site / f"{TITLE}.mp4").as_uri()


@pytest.fixture
def binaries(qtbot):
    service = BinaryService(path_env=PATH or "")
    yield service
    service.shutdown()


@pytest.fixture
def jobs(binaries):
    runner = JobRunner(binaries)
    yield runner
    runner.shutdown()


def make_request(url: str, out: Path, format_id="mp3", bitrate=192) -> ExtractRequest:
    return ExtractRequest(
        url=url,
        format=format_by_id(format_id),
        quality=Quality(bitrate_kbps=bitrate),
        output_folder=out,
        ffmpeg_dir=FFMPEG.parent,
        details_header="integration test",
        ytdlp_extra_args=FILE_URLS,
    )


class Job:
    def __init__(self, jobs: JobRunner, request: ExtractRequest):
        self.events = []
        self.outcomes: list[JobOutcome] = []
        handle = jobs.start(extract_audio(request))
        handle.event.connect(self.events.append)
        handle.finished.connect(self.outcomes.append)

    def wait(self, qtbot, timeout=60_000) -> JobOutcome:
        qtbot.waitUntil(lambda: len(self.outcomes) > 0, timeout=timeout)
        return self.outcomes[0]

    def stage_reached(self, stage: Stage) -> bool:
        return StageChanged(0, stage) in self.events


# -- ADR 0008: text reaches ffmpeg intact --------------------------------------------


@pytest.mark.parametrize("format_id", [fmt.id for fmt in FORMATS])
def test_tags_written_through_qprocess_are_not_decomposed(qtbot, tmp_path, site, format_id):
    """Run through ProcessRunner on purpose: QProcess is what decomposes arguments,
    so the same test with subprocess would pass even with the bug."""
    title = "Café 한글 = ; # \\ Ångström"
    artist = "Zoë"
    assert unicodedata.is_normalized("NFC", title)
    tags_file = tmp_path / "tags.txt"
    tags_file.write_text(ffmetadata_text({"title": title, "artist": artist}), encoding="utf-8")
    fmt = format_by_id(format_id)
    output = tmp_path / f"tagged.{fmt.extension}"
    args = convert_args(
        site / f"{TITLE}.mp4", output, fmt, Quality(bit_depth=16), None, metadata_file=tags_file
    )

    runner = ProcessRunner(FFMPEG, args, child_environment(os.environ))
    with qtbot.waitSignal(runner.finished, timeout=60_000) as finished:
        runner.start()
    result = finished.args[0]
    assert result.ok, result.stderr_tail

    tags = probe(output)
    assert tags["TAG:title"] == title  # byte for byte: composed, special characters intact
    assert tags["TAG:artist"] == artist
    assert "TAG:comment" not in tags  # only our tags, not the source's


# -- the pipeline through the real runner ----------------------------------------------


def test_extraction_end_to_end(qtbot, jobs, video_url, out, temp_root):
    job = Job(jobs, make_request(video_url, out))
    outcome = job.wait(qtbot)

    final = out / f"{TITLE}.mp3"
    item = outcome.items[0]
    assert item.status is ItemStatus.DONE, item.failure
    assert item.output_path == final
    assert names(out) == [final.name]  # nothing else, hidden files included
    assert names(temp_root) == []  # the download and the helper files are gone
    assert outcome.cancelled is False and outcome.failure is None

    # In order: started, lookup, title, download with progress, convert, finished.
    kinds = [type(event) for event in job.events]
    assert kinds[0] is ItemStarted and kinds[-1] is ItemFinished
    stages = [event.stage for event in job.events if isinstance(event, StageChanged)]
    assert stages == [Stage.LOOKUP, Stage.DOWNLOAD, Stage.CONVERT]
    info = next(event for event in job.events if isinstance(event, ItemInfo))
    assert info.title == TITLE
    assert job.events.index(info) < job.events.index(StageChanged(0, Stage.DOWNLOAD))
    download = job.events.index(StageChanged(0, Stage.DOWNLOAD))
    convert = job.events.index(StageChanged(0, Stage.CONVERT))
    assert Progress(0, 1.0) in job.events[download:convert]  # real yt-dlp progress lines

    described = probe(final)
    assert described["codec_name"] == "mp3"
    assert int(described["bit_rate"]) == pytest.approx(192_000, rel=0.1)
    assert float(described["duration"]) == pytest.approx(3.0, abs=0.2)  # the full length
    assert described["TAG:title"] == TITLE
    assert unicodedata.is_normalized("NFC", described["TAG:title"])
    assert "TAG:comment" not in described


@pytest.mark.parametrize("format_id", ["wav", "flac", "aiff"])
def test_lossless_formats_are_16_bit_at_the_source_rate(qtbot, jobs, video_url, out, temp_root, format_id):
    outcome = Job(jobs, make_request(video_url, out, format_id)).wait(qtbot)
    final = outcome.items[0].output_path
    assert final == out / f"{TITLE}.{format_id}"
    described = probe(final)
    assert bit_depth(described) == 16
    assert described["sample_rate"] == "44100"
    assert described["TAG:title"] == TITLE
    assert names(temp_root) == []


def test_m4a_with_bitrate(qtbot, jobs, video_url, out, temp_root):
    outcome = Job(jobs, make_request(video_url, out, "m4a", bitrate=128)).wait(qtbot)
    described = probe(outcome.items[0].output_path)
    assert described["codec_name"] == "aac"
    assert described["TAG:title"] == TITLE


def test_same_url_twice_gives_two_files_the_first_unchanged(qtbot, jobs, video_url, out, temp_root):
    Job(jobs, make_request(video_url, out)).wait(qtbot)
    first = (out / f"{TITLE}.mp3").read_bytes()
    outcome = Job(jobs, make_request(video_url, out)).wait(qtbot)
    assert outcome.items[0].output_path == out / f"{TITLE} (1).mp3"
    assert names(out) == [f"{TITLE} (1).mp3", f"{TITLE}.mp3"]
    assert (out / f"{TITLE}.mp3").read_bytes() == first


def test_the_users_own_ytdlp_configuration_is_ignored(qtbot, jobs, video_url, out, temp_root, tmp_path, monkeypatch):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    config_home = tmp_path / "config"
    (config_home / "yt-dlp").mkdir(parents=True)
    (config_home / "yt-dlp" / "config").write_text(
        f"-P {elsewhere}\n-o configured-name.%(ext)s\n-x\n--audio-format opus\n"
    )
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config_home))
    # The configuration is real: yt-dlp itself picks it up.
    seen = subprocess.run(
        [str(YTDLP), "--verbose", "--simulate", "--enable-file-urls", video_url],
        capture_output=True, text=True, env=child_environment(os.environ), timeout=60,
    )  # fmt: skip
    assert "configured-name" in seen.stderr or str(config_home) in seen.stderr

    outcome = Job(jobs, make_request(video_url, out)).wait(qtbot)

    assert outcome.items[0].output_path == out / f"{TITLE}.mp3"
    assert names(out) == [f"{TITLE}.mp3"]
    assert names(elsewhere) == []
    assert names(temp_root) == []


def test_missing_video_is_a_classified_failure(qtbot, jobs, site, out, temp_root):
    outcome = Job(jobs, make_request((site / "no-such-video.mp4").as_uri(), out)).wait(qtbot)
    item = outcome.items[0]
    assert item.status is ItemStatus.FAILED
    assert item.failure.message
    assert "ERROR:" in item.failure.details and "integration test" in item.failure.details
    assert names(out) == [] and names(temp_root) == []


def test_cancel_while_converting_leaves_nothing_behind(qtbot, jobs, site, out, temp_root):
    (out / "earlier.mp3").write_bytes(b"from an earlier job")
    job = Job(jobs, make_request((site / "long.flac").as_uri(), out))
    qtbot.waitUntil(lambda: job.stage_reached(Stage.CONVERT), timeout=60_000)
    qtbot.waitUntil(lambda: any(".partial." in name for name in names(out)), timeout=10_000)
    assert tool_processes_using(out, temp_root)

    started = time.monotonic()
    jobs.cancel()
    outcome = job.wait(qtbot, timeout=5000)
    assert time.monotonic() - started < 2.0

    assert outcome == JobOutcome(items={}, cancelled=True)
    assert names(out) == ["earlier.mp3"]  # unchanged from before Start
    assert names(temp_root) == []
    qtbot.waitUntil(lambda: not tool_processes_using(out, temp_root), timeout=2000)


def test_read_only_output_folder_after_start_names_that_folder(qtbot, jobs, video_url, out, temp_root):
    if os.geteuid() == 0:
        pytest.skip("root can write anywhere")
    job = Job(jobs, make_request(video_url, out))
    qtbot.waitUntil(lambda: job.stage_reached(Stage.DOWNLOAD), timeout=60_000)
    out.chmod(0o555)  # made read-only after Start, before the final file is written
    try:
        outcome = job.wait(qtbot)
    finally:
        out.chmod(0o755)
    failure = outcome.items[0].failure
    assert failure is not None
    assert str(out) in failure.message and "cannot be written to" in failure.message
    assert names(out) == [] and names(temp_root) == []


# -- the view ----------------------------------------------------------------------


def test_view_end_to_end(qtbot, binaries, jobs, video_url, out, temp_root, tmp_path, monkeypatch):
    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    context = AppContext(binaries=binaries, jobs=jobs, settings=settings)
    context.settings_for("extract").write(ExtractPrefs(folder=out).to_mapping())
    view = ExtractView(context)
    qtbot.addWidget(view)
    view.show()
    # The only two departures from real use: a file:// address is let through,
    # and yt-dlp is allowed to read it.
    monkeypatch.setattr(view_module, "looks_like_url", lambda text: True)
    monkeypatch.setattr(
        view,
        "_make_pipeline",
        lambda request: extract_audio(dataclasses.replace(request, ytdlp_extra_args=FILE_URLS)),
    )
    revealed = []
    monkeypatch.setattr(view, "_reveal", revealed.append)

    view.picker.format_combo.setCurrentIndex(view.picker.format_combo.findData("flac"))
    view.url_edit.setText(video_url)
    view.start_button.click()
    assert view.is_running
    qtbot.waitUntil(lambda: not view.is_running, timeout=60_000)

    assert view.status_label.text() == f"Saved: {TITLE}.flac", view.message_view.message_label.text()
    assert view.title_label.text().startswith(TITLE)
    assert names(out) == [f"{TITLE}.flac"]
    assert names(temp_root) == []
    assert bit_depth(probe(out / f"{TITLE}.flac")) == 16
    assert view.url_edit.text() == ""
    view.reveal_button.click()
    assert revealed == [out / f"{TITLE}.flac"]
