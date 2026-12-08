"""ConvertView against scripted stand-ins for ffprobe and ffmpeg.

The same flows against the real tools are in tests/integration/test_convert_view.py.
"""

from pathlib import Path

import pytest
from PySide6.QtCore import QMimeData, QPoint, QSettings, Qt, QUrl
from PySide6.QtGui import QDropEvent

from studio_toolbox.app.context import AppContext
from studio_toolbox.app.formatting import format_duration
from studio_toolbox.core.binaries import Binary
from studio_toolbox.core.formats import Quality
from studio_toolbox.core.jobs import ProcessSpec
from studio_toolbox.runtime.binary_service import BinaryService
from studio_toolbox.runtime.job_runner import JobRunner
from studio_toolbox.tools.convert import view as view_module
from studio_toolbox.tools.convert.prefs import ConvertPrefs, LocationMode
from studio_toolbox.tools.convert.view import (
    ConvertView,
    batch_summary,
    expand_folders,
)

STATUS = 3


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
def music(tmp_path):
    folder = tmp_path / "music"
    folder.mkdir()
    return folder


def open_view(qtbot, context) -> ConvertView:
    view = ConvertView(context)
    qtbot.addWidget(view)
    view.show()
    return view


@pytest.fixture
def view(qtbot, context):
    view = open_view(qtbot, context)
    yield view
    view._probes.shutdown()


def add(qtbot, view: ConvertView, *paths: Path) -> None:
    view.add_paths(paths)
    qtbot.waitUntil(lambda: not view._probes.is_busy, timeout=10_000)


def run_to_end(qtbot, view: ConvertView) -> None:
    view.start_button.click()
    assert view.is_running
    qtbot.waitUntil(lambda: not view.is_running, timeout=15_000)


def column(view: ConvertView, index: int) -> list[str]:
    items = [view.file_list.topLevelItem(i) for i in range(view.file_list.topLevelItemCount())]
    return [item.text(index) for item in items]


def names(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.iterdir())


# -- helpers -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("seconds", "text"),
    [(None, "—"), (0, "0:00"), (7.4, "0:07"), (187, "3:07"), (3723, "1:02:03"), (59.6, "1:00")],
)
def test_format_duration(seconds, text):
    assert format_duration(seconds) == text


def test_expand_folders_takes_direct_visible_files_only(tmp_path):
    folder = tmp_path / "album"
    (folder / "sub").mkdir(parents=True)
    for name in ("b.wav", "A.wav", ".DS_Store", "sub/deep.wav"):
        (folder / name).write_text("x")
    single = tmp_path / "single.mp3"
    single.write_text("x")
    assert expand_folders([folder, single]) == [folder / "A.wav", folder / "b.wav", single]


# -- adding files (C1) -------------------------------------------------------------


def test_added_files_show_name_duration_and_format(qtbot, view, music, scripted_file):
    add(
        qtbot,
        view,
        scripted_file(music, "take1.wav", probe={"duration": 187}),
        scripted_file(music, "clip.MP4", probe={"duration": 3723.2}),
        scripted_file(music, "stream.flac", probe={"duration": None}),
    )
    assert column(view, 0) == ["take1.wav", "clip.MP4", "stream.flac"]
    assert column(view, 1) == ["3:07", "1:02:03", "—"]
    assert column(view, 2) == ["WAV", "MP4", "FLAC"]
    assert column(view, STATUS) == ["", "", ""]
    assert view.file_list.topLevelItem(0).toolTip(0) == str(music / "take1.wav")
    assert not view.message_view.isVisible()
    assert not view.list_hint.isVisible()


def test_adding_appends_and_never_duplicates(qtbot, view, music, scripted_file):
    a = scripted_file(music, "a.wav")
    b = scripted_file(music, "b.wav")
    add(qtbot, view, a)
    add(qtbot, view, a, b, b)
    assert column(view, 0) == ["a.wav", "b.wav"]

    add(qtbot, view, b, music / "." / "a.wav")  # the same files, spelled differently
    assert column(view, 0) == ["a.wav", "b.wav"]
    assert "already in the list" in view.message_view.message_label.text()


def test_dropping_a_folder_adds_its_files_but_not_subfolders(qtbot, view, music, scripted_file):
    scripted_file(music, "b.wav")
    scripted_file(music, "a.wav")
    (music / "sub").mkdir()
    scripted_file(music / "sub", "deep.wav")

    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(music)), QUrl("https://example.com/not-a-file")])
    drop = QDropEvent(
        QPoint(10, 10),
        Qt.DropAction.CopyAction,
        mime,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    view.dropEvent(drop)
    qtbot.waitUntil(lambda: not view._probes.is_busy, timeout=10_000)

    assert column(view, 0) == ["a.wav", "b.wav"]


def test_files_without_audio_are_skipped_with_one_message(qtbot, view, music, scripted_file):
    notes = music / "notes.txt"
    notes.write_text("not audio")
    add(
        qtbot,
        view,
        scripted_file(music, "good.wav"),
        notes,
        scripted_file(music, "silent.mp4", probe={"audio": False}),
    )
    assert column(view, 0) == ["good.wav"]
    message = view.message_view.message_label.text()
    assert message.startswith("2 files were not added.")
    assert "notes.txt: The file is damaged or not in a format FFmpeg can read." in message
    assert "silent.mp4: No audio was found in the file." in message


def test_many_skipped_files_are_summarised_with_the_full_list_in_details(
    qtbot, view, music, scripted_file
):
    paths = [scripted_file(music, f"{n}.jpg", probe={"audio": False}) for n in range(8)]
    add(qtbot, view, *paths)
    assert view.file_list.topLevelItemCount() == 0
    message = view.message_view.message_label.text()
    assert message.startswith("8 files were not added.")
    assert "… and 3 more" in message
    details = view.message_view.details_text.toPlainText()
    assert all(str(path) in details for path in paths)


def test_picker_adds_files_and_remembers_its_folder(qtbot, view, context, music, scripted_file, monkeypatch):
    a = scripted_file(music, "a.wav")
    opened_in = []

    def pick():
        opened_in.append(view._prefs.picker_dir)
        return [a]

    monkeypatch.setattr(view, "_pick_files", pick)
    view.add_button.click()
    qtbot.waitUntil(lambda: not view._probes.is_busy, timeout=10_000)

    assert column(view, 0) == ["a.wav"]
    assert context.settings_for("convert").read()["picker_dir"] == str(music)
    view.add_button.click()
    assert opened_in == [None, music]


def test_remove_and_clear(qtbot, view, music, scripted_file):
    add(qtbot, view, *(scripted_file(music, f"{n}.wav") for n in "abc"))
    assert not view.remove_button.isEnabled()  # nothing selected
    assert view.clear_button.isEnabled()

    view.file_list.setCurrentItem(view.file_list.topLevelItem(1))
    assert view.remove_button.isEnabled()
    view.remove_button.click()
    assert column(view, 0) == ["a.wav", "c.wav"]

    view.clear_button.click()
    assert column(view, 0) == []
    assert not view.clear_button.isEnabled()
    assert not view.start_button.isEnabled()
    assert view.list_hint.isVisible()


# -- start conditions (C5.1, C6.1, C3.3) -------------------------------------------


def test_start_needs_files(qtbot, view, music, scripted_file):
    assert not view.start_button.isEnabled()
    add(qtbot, view, scripted_file(music, "a.wav"))
    assert view.start_button.isEnabled()


def test_start_needs_the_tools_and_recovers_when_they_return(
    qtbot, view, context, music, scripted_file, scripted_media_dir
):
    add(qtbot, view, scripted_file(music, "a.wav"))
    ffmpeg = scripted_media_dir / "ffmpeg"
    script = ffmpeg.read_text()

    ffmpeg.unlink()  # uninstalled while the app is open: noticed when Start is pressed
    view.start_button.click()
    assert not view.is_running
    assert context.binaries.missing([Binary.FFMPEG]) == [Binary.FFMPEG]
    assert not view.start_button.isEnabled()
    assert names(music) == ["a.wav"]

    ffmpeg.write_text(script)
    ffmpeg.chmod(0o755)
    context.binaries.refresh()  # "Check again"
    assert view.start_button.isEnabled()


def test_start_is_unavailable_while_another_job_runs(qtbot, view, context, music, scripted_file):
    add(qtbot, view, scripted_file(music, "a.wav"))
    slow = scripted_file(music, "slow.wav", ffmpeg={"sleep": 0.5})

    def another_tools_job():
        yield ProcessSpec(Binary.FFMPEG, ("-i", str(slow), str(music / "other-output.tmp")))

    context.jobs.start(another_tools_job())
    assert not view.start_button.isEnabled()
    assert view.picker.isEnabled()  # not this view's job: its choices stay editable
    assert view.add_button.isEnabled()
    qtbot.waitUntil(lambda: not context.jobs.is_busy, timeout=10_000)
    assert view.start_button.isEnabled()


def test_missing_destination_folder_prevents_the_start(qtbot, view, tmp_path, music, scripted_file):
    out = tmp_path / "out"
    out.mkdir()
    add(qtbot, view, scripted_file(music, "a.wav"))
    view.folder_field.set_folder(out)
    view.chosen_folder_radio.click()
    out.rmdir()

    view.start_button.click()

    assert not view.is_running
    assert view.message_view.heading_label.text() == "The conversion was not started"
    assert "does not exist" in view.message_view.message_label.text()
    assert column(view, STATUS) == [""]
    assert names(music) == ["a.wav"]


def test_chosen_folder_mode_without_a_folder_asks_for_one(qtbot, view, music, scripted_file):
    add(qtbot, view, scripted_file(music, "a.wav"))
    view.chosen_folder_radio.click()
    view.start_button.click()
    assert not view.is_running
    assert "Choose an output folder first" in view.message_view.message_label.text()


# -- running (C3, C4, C5) ----------------------------------------------------------


def test_successful_batch(qtbot, view, music, scripted_file):
    add(qtbot, view, *(scripted_file(music, f"take{n}.wav") for n in (1, 2, 3)))
    run_to_end(qtbot, view)

    assert column(view, STATUS) == ["Done: take1.mp3", "Done: take2.mp3", "Done: take3.mp3"]
    assert view.status_label.text() == "3 converted"
    assert names(music) == ["take1.mp3", "take1.wav", "take2.mp3", "take2.wav", "take3.mp3", "take3.wav"]
    assert (music / "take2.mp3").read_bytes() == b"converted from take2.wav"
    assert not view.message_view.isVisible()
    assert view.start_button.isEnabled()  # can be started again explicitly
    assert not view.cancel_button.isVisible()
    assert not view.overall_bar.isVisible()


def test_progress_and_locked_controls_while_running(qtbot, view, context, music, scripted_file):
    add(
        qtbot,
        view,
        scripted_file(music, "a.wav"),
        scripted_file(music, "b.wav", probe={"duration": 20}, ffmpeg={"sleep": 60}),
        scripted_file(music, "c.wav"),
    )
    view.file_list.setCurrentItem(view.file_list.topLevelItem(0))
    view.start_button.click()
    qtbot.waitUntil(lambda: column(view, STATUS)[1] == "Converting 25%", timeout=10_000)

    assert column(view, STATUS) == ["Done: a.mp3", "Converting 25%", "Waiting"]
    assert view.status_label.text() == "2 of 3 files"
    assert view.overall_bar.isVisible()
    assert (view.overall_bar.value(), view.overall_bar.maximum()) == (125, 300)
    for locked in (
        view.add_button,
        view.remove_button,
        view.clear_button,
        view.picker,
        view.source_folder_radio,
        view.chosen_folder_radio,
        view.folder_field,
        view.start_button,
    ):
        assert not locked.isEnabled()
    assert view.cancel_button.isVisible() and view.cancel_button.isEnabled()

    # Nothing can change the list while the job runs.
    view.remove_selected()
    view.clear()
    view.add_paths([scripted_file(music, "late.wav")])
    assert column(view, 0) == ["a.wav", "b.wav", "c.wav"]

    view.cancel_button.click()
    qtbot.waitUntil(lambda: not view.is_running, timeout=3000)


def test_unknown_duration_shows_no_percentage(qtbot, view, music, scripted_file):
    add(qtbot, view, scripted_file(music, "a.wav", probe={"duration": None}, ffmpeg={"sleep": 60}))
    view.start_button.click()
    qtbot.waitUntil(lambda: column(view, STATUS) == ["Converting…"], timeout=10_000)
    qtbot.wait(700)  # the fake has printed its progress lines by now
    assert column(view, STATUS) == ["Converting…"]
    view.cancel()
    qtbot.waitUntil(lambda: not view.is_running, timeout=3000)


def test_cancel_removes_the_partial_and_keeps_finished_files(qtbot, view, context, music, scripted_file):
    add(
        qtbot,
        view,
        scripted_file(music, "a.wav"),
        scripted_file(music, "b.wav", ffmpeg={"sleep": 60}),
        scripted_file(music, "c.wav"),
    )
    view.start_button.click()
    qtbot.waitUntil(lambda: column(view, STATUS)[1].startswith("Converting 5"), timeout=10_000)
    assert any(".partial." in name for name in names(music))

    view.cancel_button.click()
    assert view.status_label.text() == "Cancelling…"
    assert not view.cancel_button.isEnabled()
    qtbot.waitUntil(lambda: not view.is_running, timeout=2000)  # "within about 2 seconds"

    assert column(view, STATUS) == ["Done: a.mp3", "Cancelled", "Cancelled"]
    assert view.status_label.text() == "1 converted, 2 cancelled"
    assert names(music) == ["a.mp3", "a.wav", "b.wav", "c.wav"]
    assert not context.jobs.is_busy
    assert view.start_button.isEnabled() and view.add_button.isEnabled()


def test_existing_names_are_kept_and_the_new_file_is_numbered(qtbot, view, music, scripted_file):
    (music / "a.mp3").write_bytes(b"already there")
    add(qtbot, view, scripted_file(music, "a.wav"))
    run_to_end(qtbot, view)
    run_to_end(qtbot, view)  # starting again explicitly converts again

    assert column(view, STATUS) == ["Done: a (2).mp3"]
    assert (music / "a.mp3").read_bytes() == b"already there"
    assert names(music) == ["a (1).mp3", "a (2).mp3", "a.mp3", "a.wav"]


def test_output_goes_to_the_chosen_folder_in_the_chosen_format(qtbot, view, tmp_path, music, scripted_file, scripted_media_dir, monkeypatch):
    log = tmp_path / "tools.log"
    monkeypatch.setenv("STB_FAKE_LOG", str(log))
    out = tmp_path / "out"
    out.mkdir()
    add(qtbot, view, scripted_file(music, "a.wav"), scripted_file(music, "b.wav"))
    view.picker.format_combo.setCurrentIndex(view.picker.format_combo.findData("flac"))
    view.folder_field.set_folder(out)
    view.chosen_folder_radio.click()
    run_to_end(qtbot, view)

    assert names(out) == ["a.flac", "b.flac"]
    assert names(music) == ["a.wav", "b.wav"]
    assert view.file_list.topLevelItem(0).toolTip(STATUS) == str(out / "a.flac")
    # One after another, in list order.
    ffmpeg_runs = [line.split()[1:3] for line in log.read_text().splitlines() if line.startswith("ffmpeg")]
    assert ffmpeg_runs == [["start", "a.wav"], ["end", "a.wav"], ["start", "b.wav"], ["end", "b.wav"]]


# -- failures (C6) -----------------------------------------------------------------


def test_a_failed_file_is_reported_and_the_batch_continues(qtbot, view, music, scripted_file):
    stderr = "[in#0 @ 0x1] Error opening input: Invalid data found when processing input"
    add(
        qtbot,
        view,
        scripted_file(music, "a.wav"),
        scripted_file(music, "bad.wav", ffmpeg={"exit": 183, "stderr": stderr}),
        scripted_file(music, "c.wav"),
        scripted_file(music, "worse.wav", ffmpeg={"exit": 1, "stderr": "something unexpected"}),
    )
    run_to_end(qtbot, view)

    assert column(view, STATUS) == ["Done: a.mp3", "Failed", "Done: c.mp3", "Failed"]
    assert view.status_label.text() == "2 converted, 2 failed"
    assert names(music) == ["a.mp3", "a.wav", "bad.wav", "c.mp3", "c.wav", "worse.wav"]

    # The first failure is shown, with the raw tool output behind Details.
    shown = view.message_view
    assert shown.isVisible()
    assert shown.heading_label.text() == "bad.wav was not converted"
    assert "could not be read as audio" in shown.message_label.text()
    assert stderr in shown.details_text.toPlainText()
    assert "Exit code 183." in shown.details_text.toPlainText()
    assert view.file_list.currentItem() is view.file_list.topLevelItem(1)

    # Selecting another failed row shows that one.
    view.file_list.setCurrentItem(view.file_list.topLevelItem(3))
    assert shown.heading_label.text() == "worse.wav was not converted"
    assert "something unexpected" in shown.details_text.toPlainText()

    # The app is as usable as before.
    assert view.start_button.isEnabled()


def test_disk_full_stops_the_batch(qtbot, view, music, scripted_file, fixture_text):
    add(
        qtbot,
        view,
        scripted_file(music, "a.wav"),
        scripted_file(
            music, "b.wav", ffmpeg={"exit": 228, "stderr": fixture_text("ffmpeg/error_disk_full.txt")}
        ),
        scripted_file(music, "c.wav"),
    )
    run_to_end(qtbot, view)

    assert column(view, STATUS) == ["Done: a.mp3", "Failed", "Not converted"]
    assert view.status_label.text() == "1 converted, 1 failed, 1 not converted"
    assert "disk is full" in view.message_view.message_label.text()
    assert names(music) == ["a.mp3", "a.wav", "b.wav", "c.wav"]


def test_a_broken_pipeline_is_reported_and_the_view_recovers(qtbot, view, music, scripted_file, monkeypatch):
    real_convert_batch = view_module.convert_batch

    def broken(request):
        yield from ()
        raise RuntimeError("a bug in the pipeline")

    add(qtbot, view, scripted_file(music, "a.wav"))
    monkeypatch.setattr(view_module, "convert_batch", broken)
    run_to_end(qtbot, view)

    shown = view.message_view
    assert shown.heading_label.text() == "The conversion stopped"
    assert "unexpected problem" in shown.message_label.text()
    assert "RuntimeError: a bug in the pipeline" in shown.details_text.toPlainText()
    assert column(view, STATUS) == ["Not converted"]

    monkeypatch.setattr(view_module, "convert_batch", real_convert_batch)
    run_to_end(qtbot, view)
    assert column(view, STATUS) == ["Done: a.mp3"]
    assert not shown.isVisible()


def test_batch_summary_wording():
    assert batch_summary([]) == "0 converted"


# -- preferences (C7) --------------------------------------------------------------


def test_choices_are_remembered_between_launches(qtbot, context, tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    first = open_view(qtbot, context)
    first.picker.format_combo.setCurrentIndex(first.picker.format_combo.findData("flac"))
    first.picker.sample_rate_combo.setCurrentIndex(first.picker.sample_rate_combo.findData(44100))
    first.folder_field.set_folder(out)
    first.chosen_folder_radio.click()
    first._probes.shutdown()

    second = open_view(qtbot, context)
    assert second.picker.format().id == "flac"
    assert second.picker.quality() == Quality(sample_rate=44100)
    assert second.picker.sample_rate_combo.currentText() == "44.1 kHz"
    assert second.chosen_folder_radio.isChecked()
    assert second.folder_field.folder() == out
    assert second.folder_field.isEnabled()
    assert not second.message_view.isVisible()
    second._probes.shutdown()


def test_defaults_on_first_launch(qtbot, view):
    assert view.picker.format().id == "mp3"
    assert view.picker.quality() == Quality(bitrate_kbps=320)
    assert view.source_folder_radio.isChecked()
    assert not view.folder_field.isEnabled()
    assert view.list_hint.isVisible()
    assert not view.message_view.isVisible()


def test_remembered_folder_that_has_gone_falls_back_and_says_so(qtbot, context, tmp_path):
    gone = tmp_path / "gone"
    prefs = ConvertPrefs(location_mode=LocationMode.CHOSEN_FOLDER, folder=gone)
    context.settings_for("convert").write(prefs.to_mapping())

    view = open_view(qtbot, context)

    assert view.source_folder_radio.isChecked()
    assert view.message_view.isVisible()
    message = view.message_view.message_label.text()
    assert str(gone) in message and "no longer exists" in message
    view._probes.shutdown()
