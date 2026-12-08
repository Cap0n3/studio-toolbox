"""ExtractView against scripted stand-ins for yt-dlp and ffmpeg.

The real tools are used in tests/integration/test_extract.py.
"""

import tempfile
from datetime import date
from pathlib import Path

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtGui import QGuiApplication

from studio_toolbox.app.context import AppContext
from studio_toolbox.core.binaries import Binary
from studio_toolbox.core.formats import Quality
from studio_toolbox.core.jobs import ProcessSpec
from studio_toolbox.runtime.binary_service import BinaryService
from studio_toolbox.runtime.job_runner import JobRunner
from studio_toolbox.tools.extract.prefs import ExtractPrefs
from studio_toolbox.tools.extract.view import ExtractView, looks_like_url, ytdlp_age_notice

URL = "https://example.com/watch?v=1"


@pytest.fixture
def settings(tmp_path):
    return QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)


@pytest.fixture
def context(qtbot, scripted_media_dir, settings):
    binaries = BinaryService(search_dirs=(str(scripted_media_dir),), path_env="")
    jobs = JobRunner(binaries)
    yield AppContext(binaries=binaries, jobs=jobs, settings=settings)
    jobs.shutdown()
    binaries.shutdown()


@pytest.fixture
def out(tmp_path, context):
    """The output folder, already saved as the user's choice."""
    folder = tmp_path / "out"
    folder.mkdir()
    context.settings_for("extract").write(ExtractPrefs(folder=folder).to_mapping())
    return folder


@pytest.fixture
def temp_root(tmp_path, monkeypatch):
    root = tmp_path / "system-temp"
    root.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(root))
    return root


def open_view(qtbot, context) -> ExtractView:
    view = ExtractView(context)
    qtbot.addWidget(view)
    view.show()
    return view


@pytest.fixture
def view(qtbot, context, out, temp_root):
    return open_view(qtbot, context)


def run_to_end(qtbot, view: ExtractView, url: str = URL) -> None:
    view.url_edit.setText(url)
    view.start_button.click()
    assert view.is_running
    qtbot.waitUntil(lambda: not view.is_running, timeout=15_000)


def names(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.iterdir())


class StatusLog:
    """Every distinct text the status line shows during a job, in order."""

    def __init__(self, view: ExtractView):
        self.texts: list[str] = []
        self._view = view

    def attach(self) -> None:
        """Call right after Start; the view's own handlers are already connected."""
        self._record()
        self._view._handle.event.connect(self._record)
        self._view._handle.finished.connect(self._record)

    def _record(self, *_):
        text = self._view.status_label.text()
        if not self.texts or self.texts[-1] != text:
            self.texts.append(text)


# -- helpers -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("https://www.youtube.com/watch?v=aqz-KE-bpKQ", True),
        ("  http://example.com/v/1  ", True),
        ("HTTPS://EXAMPLE.COM/x", True),
        ("", False),
        ("   ", False),
        ("example.com/video", False),
        ("ftp://example.com/video", False),
        ("file:///Users/me/video.mp4", False),
        ("https://", False),
        ("https://localhost", False),
        ("https://example.com/a video", False),
        ("see https://example.com/v", False),
        ("https://[bad", False),
    ],
)
def test_looks_like_url(text, expected):
    assert looks_like_url(text) is expected


@pytest.mark.parametrize(
    ("version", "shown"),
    [("2026.08.19", True), ("2026.09.09", False), ("2026.12.01", False), (None, False), ("?", False)],
)
def test_ytdlp_age_notice(version, shown):
    notice = ytdlp_age_notice(version, date(2026, 12, 8))  # 111, 90 and 7 days old
    assert bool(notice) is shown
    if shown:
        assert "111 days old" in notice and "brew upgrade yt-dlp" in notice


# -- start conditions (E1, E6.1-E6.3, E3.5) --------------------------------------


def test_start_needs_something_that_looks_like_a_url(qtbot, view):
    assert not view.start_button.isEnabled()
    view.url_edit.setText("not a url")
    assert not view.start_button.isEnabled()
    assert not view.message_view.isVisible()  # no error for a non-URL, just no Start
    view.url_edit.setText(URL)
    assert view.start_button.isEnabled()


def test_paste_takes_the_url_from_the_clipboard(qtbot, view):
    QGuiApplication.clipboard().setText(f"  {URL}\n")
    view.paste_button.click()
    assert view.url_edit.text() == URL
    assert view.start_button.isEnabled()


def test_start_needs_the_tools(qtbot, view, context, scripted_media_dir):
    view.url_edit.setText(URL)
    (scripted_media_dir / "yt-dlp").unlink()  # noticed when Start is pressed
    view.start_button.click()
    assert not view.is_running
    assert context.binaries.missing([Binary.YTDLP]) == [Binary.YTDLP]
    assert not view.start_button.isEnabled()


def test_ffprobe_is_not_needed(qtbot, view, context, scripted_media_dir):
    (scripted_media_dir / "ffprobe").unlink()
    context.binaries.refresh_paths()
    view.url_edit.setText(URL)
    assert view.start_button.isEnabled()


def test_start_is_unavailable_while_another_job_runs(qtbot, view, context):
    view.url_edit.setText(URL)

    def another_tools_job():
        yield ProcessSpec(Binary.YTDLP, ("--version",))

    context.jobs.start(another_tools_job())
    assert not view.start_button.isEnabled()
    qtbot.waitUntil(lambda: not context.jobs.is_busy, timeout=10_000)
    assert view.start_button.isEnabled()


def test_missing_output_folder_prevents_the_start(qtbot, view, out, temp_root):
    out.rmdir()
    view.url_edit.setText(URL)
    view.start_button.click()
    assert not view.is_running
    assert view.message_view.heading_label.text() == "The extraction was not started"
    assert "does not exist" in view.message_view.message_label.text()
    assert names(temp_root) == []


# -- running (E3, E4, E5) ----------------------------------------------------------


def test_successful_extraction_shows_every_stage_in_order(qtbot, view, out, temp_root, script_ytdlp, tmp_path, monkeypatch):
    log = tmp_path / "tools.log"
    monkeypatch.setenv("STB_FAKE_LOG", str(log))
    script_ytdlp(lookup={"info": {"title": "Café 한글: Live", "duration": 187}})
    statuses = StatusLog(view)
    view.url_edit.setText(URL)
    view.start_button.click()
    statuses.attach()
    qtbot.waitUntil(lambda: not view.is_running, timeout=15_000)

    assert statuses.texts == [
        "Starting…",
        "Looking up the video…",
        "Downloading…",
        "Downloading 25%",
        "Downloading 100%",
        "Converting…",
        "Converting 0%",
        "Converting 3%",
        "Saved: Café 한글- Live.mp3",
    ]
    assert view.title_label.text() == "Café 한글: Live  ·  3:07"
    assert names(out) == ["Café 한글- Live.mp3"]
    assert names(temp_root) == []
    assert not view.message_view.isVisible()
    runs = [line.split()[:3] for line in log.read_text().splitlines()]
    assert runs == [
        ["yt-dlp", "start", "lookup"],
        ["yt-dlp", "end", "lookup"],
        ["yt-dlp", "start", "download"],
        ["yt-dlp", "end", "download"],
        ["ffmpeg", "start", "source.webm"],
        ["ffmpeg", "end", "source.webm"],
    ]

    # Ready for the next URL; the choices stay.
    assert view.url_edit.text() == ""
    assert view.url_edit.isEnabled()
    assert not view.start_button.isEnabled()
    assert view.picker.isEnabled() and view.folder_field.folder() == out
    assert not view.cancel_button.isVisible() and not view.progress_bar.isVisible()


def test_created_file_can_be_revealed_in_finder(qtbot, view, out, monkeypatch):
    revealed = []
    monkeypatch.setattr(view, "_reveal", revealed.append)
    assert not view.reveal_button.isVisible()
    run_to_end(qtbot, view)
    assert view.status_label.text() == "Saved: Fake Video.mp3"
    assert view.reveal_button.isVisible()
    view.reveal_button.click()
    assert revealed == [out / "Fake Video.mp3"]


def test_revealing_a_file_deleted_since_tells_the_user(qtbot, view, out, monkeypatch):
    revealed = []
    monkeypatch.setattr(view, "_reveal", revealed.append)
    run_to_end(qtbot, view)
    (out / "Fake Video.mp3").unlink()

    view.reveal_button.click()

    assert revealed == []
    assert view.message_view.isVisible()
    assert "Fake Video.mp3" in view.message_view.message_label.text()
    assert "no longer" in view.message_view.message_label.text()
    assert view.status_label.text() == "File no longer there"
    assert not view.reveal_button.isVisible()


def test_same_url_twice_gives_two_files(qtbot, view, out):
    run_to_end(qtbot, view)
    first = (out / "Fake Video.mp3").read_bytes()
    run_to_end(qtbot, view)
    assert view.status_label.text() == "Saved: Fake Video (1).mp3"
    assert names(out) == ["Fake Video (1).mp3", "Fake Video.mp3"]
    assert (out / "Fake Video.mp3").read_bytes() == first


def test_unknown_size_and_duration_show_no_percentage(qtbot, view, script_ytdlp):
    script_ytdlp(lookup={"info": {"duration": None}}, download={"total": False})
    statuses = StatusLog(view)
    view.url_edit.setText(URL)
    view.start_button.click()
    statuses.attach()
    qtbot.waitUntil(lambda: not view.is_running, timeout=15_000)
    assert "Downloading…" in statuses.texts and "Converting…" in statuses.texts
    assert not any("%" in text for text in statuses.texts)
    assert view.title_label.text() == "Fake Video  ·  —"


def test_controls_are_locked_while_running(qtbot, view, script_ytdlp):
    script_ytdlp(download={"sleep": 60})
    view.url_edit.setText(URL)
    view.start_button.click()
    qtbot.waitUntil(lambda: view.status_label.text() == "Downloading 25%", timeout=10_000)
    for locked in (view.url_edit, view.paste_button, view.picker, view.folder_field, view.start_button):
        assert not locked.isEnabled()
    assert view.cancel_button.isVisible() and view.progress_bar.isVisible()
    assert (view.progress_bar.value(), view.progress_bar.maximum()) == (250, 1000)
    view.cancel()
    qtbot.waitUntil(lambda: not view.is_running, timeout=3000)


@pytest.mark.parametrize(
    ("script", "reached"),
    [
        ({"lookup": {"sleep": 60}}, "Looking up the video…"),
        ({"download": {"sleep": 60}}, "Downloading 25%"),
        ({"download": {"ffmpeg": {"sleep": 60}}}, "Converting 50%"),
    ],
    ids=["lookup", "download", "convert"],
)
def test_cancel_at_every_stage_leaves_nothing_behind(qtbot, view, context, out, temp_root, script_ytdlp, script, reached):
    (out / "earlier.mp3").write_bytes(b"from an earlier job")
    script_ytdlp(**script)
    view.url_edit.setText(URL)
    view.start_button.click()
    qtbot.waitUntil(lambda: view.status_label.text() == reached, timeout=10_000)
    qtbot.wait(100)

    view.cancel_button.click()
    assert view.status_label.text() == "Cancelling…"
    qtbot.waitUntil(lambda: not view.is_running, timeout=2000)  # "within about 2 seconds"

    assert view.status_label.text() == "Cancelled"
    assert names(out) == ["earlier.mp3"]  # unchanged, hidden files included
    assert names(temp_root) == []
    assert not context.jobs.is_busy
    assert not view.message_view.isVisible()
    # The URL is kept and selected, so the user can retry or paste over it.
    assert view.url_edit.text() == URL
    assert view.url_edit.selectedText() == URL
    assert view.start_button.isEnabled()
    assert not view.reveal_button.isVisible()


# -- failures (E6) -----------------------------------------------------------------


def test_playlist_url_is_refused(qtbot, view, out, temp_root, script_ytdlp, fixture_text):
    script_ytdlp(lookup={"stdout": fixture_text("ytdlp/lookup_playlist.json")})
    run_to_end(qtbot, view)
    assert view.status_label.text() == "Failed"
    assert view.message_view.heading_label.text() == "The audio was not extracted"
    assert "Playlists are not supported" in view.message_view.message_label.text()
    assert names(out) == [] and names(temp_root) == []
    assert view.url_edit.text() == URL and view.start_button.isEnabled()


@pytest.mark.parametrize(
    ("fixture", "phrase"),
    [
        ("error_unsupported_url.txt", "No video was found at this address"),
        ("error_video_unavailable.txt", "not publicly available"),
        ("error_dns.txt", "connection failed"),
    ],
)
def test_lookup_failures_show_a_plain_message_with_raw_details(qtbot, view, context, script_ytdlp, fixture_text, fixture, phrase):
    context.binaries.refresh()
    qtbot.waitUntil(lambda: context.binaries.status(Binary.YTDLP).version is not None, timeout=5000)
    stderr = fixture_text(f"ytdlp/{fixture}")
    script_ytdlp(lookup={"exit": 1, "stderr": stderr})
    run_to_end(qtbot, view)

    shown = view.message_view
    assert phrase in shown.message_label.text()
    details = shown.details_text.toPlainText()
    assert stderr.strip() in details
    assert "yt-dlp 2026.12.01 at " in details  # the installed version is visible
    assert "deno: " in details


def test_unrecognised_failure_suggests_updating_or_installing_deno(qtbot, view, script_ytdlp, monkeypatch):
    script_ytdlp(download={"exit": 1, "stderr": "ERROR: [site] x: Unable to extract something new"})
    monkeypatch.setattr(view, "_find_deno", lambda: Path("/opt/homebrew/bin/deno"))
    run_to_end(qtbot, view)
    assert "brew upgrade yt-dlp" in view.message_view.message_label.text()
    assert "deno: /opt/homebrew/bin/deno" in view.message_view.details_text.toPlainText()

    monkeypatch.setattr(view, "_find_deno", lambda: None)
    run_to_end(qtbot, view)
    assert "brew install deno" in view.message_view.message_label.text()
    assert "deno: not found" in view.message_view.details_text.toPlainText()


def test_conversion_failure_is_reported_and_cleaned_up(qtbot, view, out, temp_root, script_ytdlp, fixture_text):
    stderr = fixture_text("ffmpeg/error_disk_full.txt")
    script_ytdlp(download={"ffmpeg": {"exit": 228, "stderr": stderr}})
    run_to_end(qtbot, view)
    message = view.message_view.message_label.text()
    assert str(out) in message and "is full" in message
    assert names(out) == [] and names(temp_root) == []


def test_a_warning_on_a_successful_job_is_not_a_failure(qtbot, view, out, script_ytdlp):
    warning = "WARNING: Your yt-dlp version (2026.08.19) is older than 90 days!"
    script_ytdlp(lookup={"stderr": warning}, download={"stderr": warning})
    run_to_end(qtbot, view)
    assert view.status_label.text() == "Saved: Fake Video.mp3"
    assert not view.message_view.isVisible()


def test_a_broken_pipeline_is_reported_and_the_view_recovers(qtbot, view, out, monkeypatch):
    def broken(request):
        yield from ()
        raise RuntimeError("a bug in the pipeline")

    real = view._make_pipeline
    monkeypatch.setattr(view, "_make_pipeline", broken)
    run_to_end(qtbot, view)
    shown = view.message_view
    assert view.status_label.text() == "Stopped"
    assert shown.heading_label.text() == "The extraction stopped"
    assert "RuntimeError: a bug in the pipeline" in shown.details_text.toPlainText()

    monkeypatch.setattr(view, "_make_pipeline", real)
    run_to_end(qtbot, view)
    assert view.status_label.text() == "Saved: Fake Video.mp3"
    assert not shown.isVisible()


# -- yt-dlp age notice ---------------------------------------------------------------


def test_age_notice_appears_when_the_installed_ytdlp_is_old(qtbot, view, context, script_ytdlp):
    assert not view.age_notice.isVisible()  # version not known yet
    script_ytdlp(version="2020.01.01")
    context.binaries.refresh()
    qtbot.waitUntil(lambda: view.age_notice.isVisible(), timeout=5000)
    assert "brew upgrade yt-dlp" in view.age_notice.text()
    assert view.start_button.isEnabled() is False  # no URL yet; the notice blocks nothing
    view.url_edit.setText(URL)
    assert view.start_button.isEnabled()


def test_no_age_notice_for_a_recent_ytdlp(qtbot, view, context, script_ytdlp):
    script_ytdlp(version=date.today().strftime("%Y.%m.%d"))
    context.binaries.refresh()
    qtbot.waitUntil(lambda: context.binaries.status(Binary.YTDLP).version is not None, timeout=5000)
    assert not view.age_notice.isVisible()


# -- preferences (E7) --------------------------------------------------------------


def test_defaults_on_first_launch(qtbot, context):
    view = open_view(qtbot, context)
    assert view.picker.format().id == "mp3"
    assert view.picker.quality() == Quality(bitrate_kbps=320)
    assert view.folder_field.folder() == Path.home() / "Downloads"
    assert not view.picker.sample_rate_combo.isVisible()
    assert "bigger file, not better sound" in view.quality_note.text()


def test_lossless_formats_have_no_quality_controls(qtbot, view):
    view.picker.format_combo.setCurrentIndex(view.picker.format_combo.findData("flac"))
    for combo in (view.picker.bitrate_combo, view.picker.sample_rate_combo, view.picker.bit_depth_combo):
        assert not combo.isVisible()


def test_choices_are_remembered_and_separate_from_conversion(qtbot, context, tmp_path, monkeypatch):
    chosen = tmp_path / "chosen"
    chosen.mkdir()
    first = open_view(qtbot, context)
    first.picker.format_combo.setCurrentIndex(first.picker.format_combo.findData("m4a"))
    first.picker.bitrate_combo.setCurrentIndex(first.picker.bitrate_combo.findData(128))
    monkeypatch.setattr(first.folder_field, "_ask_folder", lambda: chosen)
    first.folder_field.choose_button.click()

    second = open_view(qtbot, context)
    assert second.picker.format().id == "m4a"
    assert second.picker.quality() == Quality(bitrate_kbps=128)
    assert second.folder_field.folder() == chosen
    assert not second.message_view.isVisible()
    assert context.settings_for("convert").read() == {}


def test_remembered_folder_that_has_gone_falls_back_to_downloads_and_says_so(qtbot, context, tmp_path):
    gone = tmp_path / "gone"
    context.settings_for("extract").write(ExtractPrefs(folder=gone).to_mapping())
    view = open_view(qtbot, context)
    assert view.folder_field.folder() == Path.home() / "Downloads"
    message = view.message_view.message_label.text()
    assert str(gone) in message and "Using Downloads instead" in message
