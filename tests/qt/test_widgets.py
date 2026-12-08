from pathlib import Path

from studio_toolbox.app.widgets.failure_view import FailureView
from studio_toolbox.app.widgets.folder_field import FolderField
from studio_toolbox.app.widgets.format_quality_picker import FormatQualityPicker
from studio_toolbox.app.widgets.missing_tools_banner import MissingToolsBanner, missing_tools_text
from studio_toolbox.core.binaries import Binary
from studio_toolbox.core.failures import FailureKind, make_failure
from studio_toolbox.core.formats import Quality
from studio_toolbox.runtime.binary_service import BinaryService

# -- MissingToolsBanner ------------------------------------------------------------


def test_missing_tools_text_gives_the_exact_install_command():
    assert missing_tools_text([Binary.FFMPEG]) == (
        "ffmpeg is not installed. Install with:  brew install ffmpeg"
    )
    assert missing_tools_text([Binary.FFMPEG, Binary.FFPROBE]) == (
        "ffmpeg and ffprobe are not installed. Install with:  brew install ffmpeg"
    )
    assert missing_tools_text([Binary.FFMPEG, Binary.YTDLP]).splitlines() == [
        "ffmpeg is not installed. Install with:  brew install ffmpeg",
        "yt-dlp is not installed. Install with:  brew install yt-dlp",
    ]


def test_banner_shows_only_what_this_tool_needs_and_check_again_redetects(
    qtbot, tmp_path, make_executable
):
    binaries = BinaryService(search_dirs=(str(tmp_path),), path_env="")
    banner = MissingToolsBanner(binaries, {Binary.FFMPEG, Binary.FFPROBE})
    qtbot.addWidget(banner)
    banner.show()

    assert banner.isVisible()
    assert "brew install ffmpeg" in banner.label.text()
    assert "yt-dlp" not in banner.label.text()  # not needed by this tool

    make_executable(tmp_path, "ffmpeg")
    assert "ffmpeg and ffprobe" in banner.label.text()  # nothing re-checked yet
    banner.check_button.click()
    assert banner.label.text().startswith("ffprobe is not installed")

    make_executable(tmp_path, "ffprobe")
    banner.check_button.click()
    assert not banner.isVisible()

    (tmp_path / "ffmpeg").unlink()
    binaries.refresh_paths()  # e.g. on Start
    assert banner.isVisible()
    binaries.shutdown()


# -- FailureView -------------------------------------------------------------------


def test_failure_view_is_hidden_until_there_is_something_to_show(qtbot):
    view = FailureView()
    qtbot.addWidget(view)
    view.show()
    view.clear()
    assert not view.isVisible()


def test_failure_view_shows_message_and_raw_details_on_demand(qtbot):
    view = FailureView()
    qtbot.addWidget(view)
    failure = make_failure(FailureKind.DISK_FULL, details="Exit code 228.\n\nNo space left")
    view.show_failure(failure, heading="take1.wav was not converted")
    view.show()

    assert view.heading_label.text() == "take1.wav was not converted"
    assert view.message_label.text() == failure.message
    assert view.details_button.isVisible()
    assert not view.details_text.isVisible()  # collapsed at first

    view.details_button.click()
    assert view.details_text.isVisible()
    assert view.details_text.toPlainText() == "Exit code 228.\n\nNo space left"

    view.details_button.click()
    assert not view.details_text.isVisible()


def test_failure_view_collapses_details_for_the_next_message(qtbot):
    view = FailureView()
    qtbot.addWidget(view)
    view.show()
    view.show_message("first", "raw")
    view.details_button.click()
    view.show_message("second, a plain notice")
    assert view.message_label.text() == "second, a plain notice"
    assert not view.details_button.isVisible()  # nothing to disclose
    assert not view.details_text.isVisible()
    assert not view.heading_label.isVisible()


# -- FormatQualityPicker -----------------------------------------------------------


def combo_texts(combo) -> list[str]:
    return [combo.itemText(i) for i in range(combo.count())]


def select(combo, text: str) -> None:
    combo.setCurrentIndex(combo.findText(text))


def test_picker_offers_the_five_formats_and_defaults(qtbot):
    picker = FormatQualityPicker()
    qtbot.addWidget(picker)
    assert combo_texts(picker.format_combo) == ["MP3", "M4A (AAC)", "WAV", "FLAC", "AIFF"]
    assert picker.format().id == "mp3"
    assert picker.quality() == Quality(bitrate_kbps=320)
    assert combo_texts(picker.bitrate_combo) == ["128 kbps", "192 kbps", "256 kbps", "320 kbps"]
    assert combo_texts(picker.sample_rate_combo) == ["Same as source", "44.1 kHz", "48 kHz"]
    assert combo_texts(picker.bit_depth_combo) == ["Same as source", "16-bit", "24-bit"]


def test_picker_shows_only_the_controls_that_apply(qtbot):
    picker = FormatQualityPicker()
    qtbot.addWidget(picker)
    picker.show()
    visible = lambda: (  # noqa: E731
        picker.bitrate_combo.isVisible(),
        picker.sample_rate_combo.isVisible(),
        picker.bit_depth_combo.isVisible(),
    )
    for lossy in ("MP3", "M4A (AAC)"):
        select(picker.format_combo, lossy)
        assert visible() == (True, False, False)
    for lossless in ("WAV", "FLAC", "AIFF"):
        select(picker.format_combo, lossless)
        assert visible() == (False, True, True)


def test_picker_keeps_quality_per_format_and_reports_changes(qtbot):
    picker = FormatQualityPicker()
    qtbot.addWidget(picker)
    changes = []
    picker.changed.connect(lambda: changes.append(None))

    select(picker.bitrate_combo, "192 kbps")
    select(picker.format_combo, "M4A (AAC)")
    assert picker.quality() == Quality(bitrate_kbps=256)  # M4A's own default
    select(picker.format_combo, "FLAC")
    assert picker.quality() == Quality()
    select(picker.sample_rate_combo, "44.1 kHz")
    select(picker.bit_depth_combo, "24-bit")
    assert picker.quality() == Quality(sample_rate=44100, bit_depth=24)
    select(picker.format_combo, "MP3")
    assert picker.quality() == Quality(bitrate_kbps=192)  # remembered

    assert len(changes) == 6
    assert picker.qualities() == {
        "mp3": Quality(bitrate_kbps=192),
        "m4a": Quality(bitrate_kbps=256),
        "wav": Quality(),
        "flac": Quality(sample_rate=44100, bit_depth=24),
        "aiff": Quality(),
    }


def test_picker_set_state_is_silent_and_tolerates_unknown_values(qtbot):
    picker = FormatQualityPicker()
    qtbot.addWidget(picker)
    changes = []
    picker.changed.connect(lambda: changes.append(None))

    picker.set_state("flac", {"flac": Quality(sample_rate=48000), "mp3": Quality(bitrate_kbps=128)})
    assert picker.format().id == "flac"
    assert picker.sample_rate_combo.currentText() == "48 kHz"
    assert picker.bit_depth_combo.currentText() == "Same as source"
    assert picker.qualities()["mp3"] == Quality(bitrate_kbps=128)

    picker.set_state("ogg", {"mp3": Quality(bitrate_kbps=999)})
    assert picker.format().id == "mp3"
    assert picker.quality() == Quality(bitrate_kbps=320)
    assert changes == []


def test_picker_without_pcm_options_shows_no_controls_for_lossless_formats(qtbot):
    picker = FormatQualityPicker(pcm_options=False)
    qtbot.addWidget(picker)
    picker.show()
    picker.set_state("wav", {"wav": Quality(sample_rate=44100, bit_depth=24)})
    assert not picker.sample_rate_combo.isVisible()
    assert not picker.bit_depth_combo.isVisible()
    assert picker.quality() == Quality()


# -- FolderField -------------------------------------------------------------------


def test_folder_field_reports_only_a_new_choice(qtbot, tmp_path, monkeypatch):
    field = FolderField()
    qtbot.addWidget(field)
    changes = []
    field.changed.connect(lambda: changes.append(None))
    assert field.folder() is None

    field.set_folder(tmp_path)  # programmatic: silent
    assert field.folder() == tmp_path
    assert field.path_edit.text() == str(tmp_path)
    assert changes == []

    answers = iter([None, tmp_path, tmp_path / "other"])  # dismissed, same, different
    monkeypatch.setattr(field, "_ask_folder", lambda: next(answers))
    field.choose_button.click()
    field.choose_button.click()
    assert (field.folder(), changes) == (tmp_path, [])
    field.choose_button.click()
    assert field.folder() == Path(tmp_path / "other")
    assert len(changes) == 1
