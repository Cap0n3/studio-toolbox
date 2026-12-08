import pytest

from studio_toolbox.core.formats import FORMATS, Quality
from studio_toolbox.tools.convert.prefs import ConvertPrefs, LocationMode


def test_defaults():
    prefs, notes = ConvertPrefs.from_mapping({})
    assert notes == ()
    assert prefs == ConvertPrefs()
    assert prefs.format.id == "mp3"
    assert prefs.quality == Quality(bitrate_kbps=320)
    assert prefs.qualities["m4a"] == Quality(bitrate_kbps=256)
    for lossless in ("wav", "flac", "aiff"):
        assert prefs.qualities[lossless] == Quality()  # same as source for both
    assert prefs.location_mode is LocationMode.SOURCE_FOLDER
    assert prefs.output_folder is None
    assert prefs.picker_dir is None


def test_round_trip(tmp_path):
    folder = tmp_path / "out"
    folder.mkdir()
    prefs = ConvertPrefs(
        format_id="flac",
        qualities={
            "mp3": Quality(bitrate_kbps=192),
            "m4a": Quality(bitrate_kbps=128),
            "wav": Quality(sample_rate=48000, bit_depth=24),
            "flac": Quality(sample_rate=44100),
            "aiff": Quality(bit_depth=16),
        },
        location_mode=LocationMode.CHOSEN_FOLDER,
        folder=folder,
        picker_dir=tmp_path,
    )
    mapping = prefs.to_mapping()

    assert all(isinstance(value, (str, int)) for value in mapping.values())
    assert mapping["format"] == "flac"
    assert mapping["quality/mp3/bitrate"] == 192
    assert mapping["quality/flac/sample_rate"] == 44100
    assert mapping["quality/flac/bit_depth"] == 0  # same as source
    assert mapping["location_mode"] == "chosen"
    assert mapping["folder"] == str(folder)
    assert ConvertPrefs.from_mapping(mapping) == (prefs, ())
    assert prefs.quality == Quality(sample_rate=44100)
    assert prefs.output_folder == folder


def test_integers_stored_as_strings_are_coerced(tmp_path):
    # The INI settings backend returns every value as a string.
    as_strings = {key: str(value) for key, value in ConvertPrefs().to_mapping().items()}
    as_strings.update({"quality/mp3/bitrate": "128", "quality/wav/bit_depth": " 24 "})
    prefs, notes = ConvertPrefs.from_mapping(as_strings)
    assert notes == ()
    assert prefs.qualities["mp3"] == Quality(bitrate_kbps=128)
    assert prefs.qualities["wav"] == Quality(bit_depth=24)


def test_every_format_has_keys(tmp_path):
    mapping = ConvertPrefs().to_mapping()
    for fmt in FORMATS:
        assert any(key.startswith(f"quality/{fmt.id}/") for key in mapping)


@pytest.mark.parametrize("stored", ["ogg", "", 7, None])
def test_unknown_format_falls_back_and_says_so(stored):
    prefs, notes = ConvertPrefs.from_mapping({"format": stored})
    assert prefs.format_id == "mp3"
    assert len(notes) == 1 and "MP3" in notes[0]


@pytest.mark.parametrize(
    ("key", "value", "format_id", "expected"),
    [
        ("quality/mp3/bitrate", 999, "mp3", Quality(bitrate_kbps=320)),
        ("quality/mp3/bitrate", "fast", "mp3", Quality(bitrate_kbps=320)),
        ("quality/m4a/bitrate", True, "m4a", Quality(bitrate_kbps=256)),
        ("quality/wav/sample_rate", 22050, "wav", Quality()),
        ("quality/flac/bit_depth", 32, "flac", Quality()),
        ("quality/aiff/bit_depth", ["x"], "aiff", Quality()),
    ],
)
def test_invalid_quality_is_reset_and_reported(key, value, format_id, expected):
    prefs, notes = ConvertPrefs.from_mapping({key: value})
    assert prefs.qualities[format_id] == expected
    assert len(notes) == 1 and "reset" in notes[0]


def test_missing_chosen_folder_falls_back_to_source_folder_and_says_so(tmp_path):
    gone = tmp_path / "gone"
    prefs, notes = ConvertPrefs.from_mapping({"location_mode": "chosen", "folder": str(gone)})
    assert prefs.location_mode is LocationMode.SOURCE_FOLDER
    assert prefs.folder is None
    assert prefs.output_folder is None
    assert len(notes) == 1
    assert str(gone) in notes[0] and "no longer exists" in notes[0]
    assert "same folder as each source file" in notes[0]


@pytest.mark.parametrize("folder", ["", "relative/path", 5])
def test_chosen_mode_without_a_usable_folder(folder):
    prefs, notes = ConvertPrefs.from_mapping({"location_mode": "chosen", "folder": folder})
    assert prefs.location_mode is LocationMode.SOURCE_FOLDER
    assert len(notes) == 1


def test_chosen_folder_that_is_a_file_does_not_count(tmp_path):
    file = tmp_path / "file.txt"
    file.write_text("x")
    prefs, notes = ConvertPrefs.from_mapping({"location_mode": "chosen", "folder": str(file)})
    assert prefs.location_mode is LocationMode.SOURCE_FOLDER
    assert len(notes) == 1


def test_stale_folder_is_dropped_silently_when_it_is_not_in_use(tmp_path):
    prefs, notes = ConvertPrefs.from_mapping(
        {
            "location_mode": "source",
            "folder": str(tmp_path / "gone"),
            "picker_dir": str(tmp_path / "also gone"),
        }
    )
    assert (prefs.folder, prefs.picker_dir, notes) == (None, None, ())


def test_chosen_folder_is_kept_while_the_mode_is_source_folder(tmp_path):
    prefs, notes = ConvertPrefs.from_mapping({"location_mode": "source", "folder": str(tmp_path)})
    assert prefs.folder == tmp_path
    assert prefs.output_folder is None
    assert notes == ()


def test_unknown_location_mode(tmp_path):
    prefs, notes = ConvertPrefs.from_mapping({"location_mode": "desktop"})
    assert prefs.location_mode is LocationMode.SOURCE_FOLDER
    assert len(notes) == 1


def test_with_changes_returns_a_new_object():
    prefs = ConvertPrefs()
    changed = prefs.with_changes(format_id="wav")
    assert (prefs.format_id, changed.format_id) == ("mp3", "wav")
    assert changed.quality == Quality()
