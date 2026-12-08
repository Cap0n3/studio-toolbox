import os

import pytest

from studio_toolbox.core.binaries import Binary, child_environment, locate


def test_binary_names_and_install_commands():
    assert Binary.FFMPEG.executable == "ffmpeg"
    assert Binary.FFPROBE.executable == "ffprobe"
    assert Binary.FFPROBE.install_command == "brew install ffmpeg"
    assert Binary.YTDLP.executable == "yt-dlp"
    assert Binary.YTDLP.install_command == "brew install yt-dlp"


def test_locate_returns_none_when_absent(tmp_path):
    assert locate(Binary.FFMPEG, search_dirs=(str(tmp_path),)) is None


def test_locate_finds_binary_in_first_matching_search_dir(tmp_path, make_executable):
    make_executable(tmp_path / "second", "ffmpeg")
    first = make_executable(tmp_path / "first", "ffmpeg")
    found = locate(
        Binary.FFMPEG, search_dirs=(str(tmp_path / "first"), str(tmp_path / "second"))
    )
    assert found == first
    assert found.is_absolute()


def test_locate_prefers_override(tmp_path, make_executable):
    make_executable(tmp_path / "brew", "yt-dlp")
    override = make_executable(tmp_path / "custom", "my-yt-dlp")
    assert locate(Binary.YTDLP, override, search_dirs=(str(tmp_path / "brew"),)) == override


def test_locate_ignores_override_that_is_not_an_executable_file(tmp_path, make_executable):
    brew = make_executable(tmp_path / "brew", "ffmpeg")
    assert locate(Binary.FFMPEG, tmp_path / "nowhere", (str(tmp_path / "brew"),)) == brew
    assert locate(Binary.FFMPEG, tmp_path, (str(tmp_path / "brew"),)) == brew  # a directory


def test_locate_skips_files_that_are_not_executable(tmp_path):
    (tmp_path / "ffmpeg").write_text("not runnable")
    assert locate(Binary.FFMPEG, search_dirs=(str(tmp_path),)) is None


def test_locate_skips_directories_named_like_the_binary(tmp_path):
    (tmp_path / "ffmpeg").mkdir()
    assert locate(Binary.FFMPEG, search_dirs=(str(tmp_path),)) is None


def test_locate_uses_path_env_only_as_last_resort(tmp_path, make_executable):
    on_path = make_executable(tmp_path / "on-path", "ffprobe")
    path_env = os.pathsep.join(["", str(tmp_path / "empty"), str(tmp_path / "on-path")])
    assert locate(Binary.FFPROBE, search_dirs=(), path_env=path_env) == on_path

    brew = make_executable(tmp_path / "brew", "ffprobe")
    assert locate(Binary.FFPROBE, None, (str(tmp_path / "brew"),), path_env) == brew


@pytest.mark.parametrize("path_env", [None, ""])
def test_locate_without_path_env_does_not_search_path(tmp_path, path_env):
    assert locate(Binary.FFMPEG, search_dirs=(str(tmp_path),), path_env=path_env) is None


def test_child_environment_puts_search_dirs_first_and_deduplicates():
    base = {"PATH": "/usr/bin:/opt/homebrew/bin:/bin", "HOME": "/Users/someone"}
    environment = child_environment(base, ("/opt/homebrew/bin", "/usr/local/bin"))
    assert environment["PATH"] == "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
    assert environment["PYTHONUTF8"] == "1"
    assert environment["HOME"] == "/Users/someone"


def test_child_environment_without_base_path():
    environment = child_environment({}, ("/opt/homebrew/bin",))
    assert environment["PATH"] == "/opt/homebrew/bin"


def test_child_environment_does_not_modify_base():
    base = {"PATH": "/usr/bin"}
    child_environment(base)
    assert base == {"PATH": "/usr/bin"}
