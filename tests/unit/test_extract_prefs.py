from pathlib import Path

import pytest

from studio_toolbox.core.formats import Quality
from studio_toolbox.tools.extract.prefs import ExtractPrefs, default_folder

DOWNLOADS = Path.home() / "Downloads"


def test_defaults():
    prefs, notes = ExtractPrefs.from_mapping({})
    assert notes == ()
    assert prefs == ExtractPrefs()
    assert default_folder() == DOWNLOADS
    assert (prefs.format.id, prefs.quality, prefs.folder) == (
        "mp3",
        Quality(bitrate_kbps=320),
        DOWNLOADS,
    )
    assert prefs.qualities == {"mp3": Quality(bitrate_kbps=320), "m4a": Quality(bitrate_kbps=256)}


def test_round_trip(tmp_path):
    prefs = ExtractPrefs(
        format_id="m4a",
        qualities={"mp3": Quality(bitrate_kbps=192), "m4a": Quality(bitrate_kbps=256)},
        folder=tmp_path,
    )
    mapping = prefs.to_mapping()
    assert mapping == {
        "format": "m4a",
        "folder": str(tmp_path),
        "quality/mp3/bitrate": 192,
        "quality/m4a/bitrate": 256,
    }
    assert ExtractPrefs.from_mapping(mapping) == (prefs, ())
    assert prefs.quality == Quality(bitrate_kbps=256)


def test_integers_stored_as_strings_are_coerced(tmp_path):
    prefs, notes = ExtractPrefs.from_mapping(
        {"format": "mp3", "quality/mp3/bitrate": "128", "folder": str(tmp_path)}
    )
    assert notes == ()
    assert prefs.quality == Quality(bitrate_kbps=128)


def test_lossless_format_has_no_quality_choice(tmp_path):
    prefs, _ = ExtractPrefs.from_mapping({"format": "flac"})
    assert prefs.format.id == "flac"
    assert prefs.quality == Quality()


@pytest.mark.parametrize("stored", ["ogg", 3, None])
def test_unknown_format_falls_back_and_says_so(stored):
    prefs, notes = ExtractPrefs.from_mapping({"format": stored})
    assert prefs.format_id == "mp3"
    assert len(notes) == 1 and "MP3" in notes[0]


@pytest.mark.parametrize("stored", [999, "fast", True, None])
def test_invalid_bitrate_is_reset_and_reported(stored):
    prefs, notes = ExtractPrefs.from_mapping({"quality/m4a/bitrate": stored})
    assert prefs.qualities["m4a"] == Quality(bitrate_kbps=256)
    assert len(notes) == 1 and "M4A" in notes[0]


def test_missing_folder_falls_back_to_downloads_and_says_so(tmp_path):
    gone = tmp_path / "gone"
    prefs, notes = ExtractPrefs.from_mapping({"folder": str(gone)})
    assert prefs.folder == DOWNLOADS
    assert len(notes) == 1
    assert str(gone) in notes[0] and "no longer exists" in notes[0] and "Downloads" in notes[0]


@pytest.mark.parametrize("stored", ["", "relative", 7])
def test_unusable_folder_value(stored):
    prefs, notes = ExtractPrefs.from_mapping({"folder": stored})
    assert prefs.folder == DOWNLOADS
    assert len(notes) == 1


def test_settings_are_separate_from_the_conversion_tools():
    # Same key names, but each tool reads only its own group (tools/<id>/...);
    # nothing here refers to conversion-only keys.
    assert not {"location_mode", "picker_dir"} & set(ExtractPrefs().to_mapping())
