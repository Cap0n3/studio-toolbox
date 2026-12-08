import pytest
from PySide6.QtCore import QSettings

from studio_toolbox.runtime.settings import SettingsStore


@pytest.fixture
def ini_path(tmp_path):
    return tmp_path / "settings.ini"


def open_settings(ini_path) -> QSettings:
    return QSettings(str(ini_path), QSettings.Format.IniFormat)


def as_text(values: dict) -> dict:
    # The INI backend returns integers as strings; prefs code coerces them.
    return {key: str(value) for key, value in values.items()}


def test_empty_group_reads_as_empty_mapping(ini_path):
    assert SettingsStore("tools/convert", open_settings(ini_path)).read() == {}


def test_values_survive_a_reopen(ini_path):
    values = {"format": "flac", "quality/flac/sample_rate": 44100, "folder": "/Users/me/Música"}
    SettingsStore("tools/convert", open_settings(ini_path)).write(values)

    read_back = SettingsStore("tools/convert", open_settings(ini_path)).read()
    assert as_text(read_back) == as_text(values)


def test_write_merges_with_existing_keys(ini_path):
    store = SettingsStore("tools/convert", open_settings(ini_path))
    store.write({"format": "mp3", "quality/mp3/bitrate": 320})
    store.write({"format": "m4a"})
    assert as_text(store.read()) == {"format": "m4a", "quality/mp3/bitrate": "320"}


def test_groups_are_isolated(ini_path):
    settings = open_settings(ini_path)
    convert = SettingsStore("tools/convert", settings)
    extract = SettingsStore("tools/extract", settings)
    convert.write({"format": "flac"})
    extract.write({"format": "mp3", "folder": "/Users/me/Downloads"})

    assert convert.read() == {"format": "flac"}
    assert extract.read() == {"format": "mp3", "folder": "/Users/me/Downloads"}
    assert settings.value("tools/convert/format") == "flac"
    # A parent group sees the nested keys with their full relative names.
    assert SettingsStore("tools", settings).read()["extract/format"] == "mp3"


@pytest.mark.parametrize("value", [1.5, True, None, ["a"], b"bytes"])
def test_only_strings_and_integers_can_be_written(ini_path, value):
    store = SettingsStore("tools/convert", open_settings(ini_path))
    with pytest.raises(TypeError):
        store.write({"format": "mp3", "bad": value})
    assert store.read() == {}  # nothing was written, not even the valid key


def test_values_of_other_types_are_left_out_when_reading(ini_path):
    settings = open_settings(ini_path)
    settings.setValue("tools/convert/format", "wav")
    settings.setValue("tools/convert/list", ["a", "b"])
    assert SettingsStore("tools/convert", settings).read() == {"format": "wav"}
