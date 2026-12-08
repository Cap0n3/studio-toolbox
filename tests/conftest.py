import json
import os
import sys
from pathlib import Path

import pytest

# Must be set before Qt is loaded so no test ever opens a window on screen.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

TESTS_DIR = Path(__file__).parent
FAKE_TOOL = TESTS_DIR / "fakes" / "fake_tool.py"
FAKE_MEDIA_TOOL = TESTS_DIR / "fakes" / "fake_media_tool.py"


@pytest.fixture
def fixture_text():
    """Read a captured tool output from tests/fixtures, e.g. "ffmpeg/error_disk_full.txt"."""

    def read(relative_path: str) -> str:
        return (TESTS_DIR / "fixtures" / relative_path).read_text(encoding="utf-8")

    return read


@pytest.fixture
def make_executable(tmp_path):
    """Create an executable file and return its path."""

    def make(directory: Path, name: str, script: str = "#!/bin/sh\nexit 0\n") -> Path:
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / name
        path.write_text(script)
        path.chmod(0o755)
        return path

    return make


@pytest.fixture
def fake_bin_dir(tmp_path, make_executable):
    """A directory where ffmpeg, ffprobe and yt-dlp are all the fake tool.

    Their arguments are fake_tool.py actions.
    """
    directory = tmp_path / "fake-bin"
    script = f'#!/bin/sh\nexec "{sys.executable}" "{FAKE_TOOL}" "$@"\n'
    for name in ("ffmpeg", "ffprobe", "yt-dlp"):
        make_executable(directory, name, script)
    return directory


@pytest.fixture
def scripted_media_dir(tmp_path, make_executable):
    """A directory with a fake ffprobe, ffmpeg and yt-dlp that tests script
    (see fakes/fake_media_tool.py)."""
    directory = tmp_path / "scripted-bin"
    for name in ("ffprobe", "ffmpeg", "yt-dlp"):
        script = f'#!/bin/sh\nexec "{sys.executable}" "{FAKE_MEDIA_TOOL}" {name} "$@"\n'
        make_executable(directory, name, script)
    return directory


@pytest.fixture
def scripted_file():
    """Write a source file that scripts the fake media tools."""

    def write(folder: Path, name: str, **script) -> Path:
        path = folder / name
        path.write_text(json.dumps(script))
        return path

    return write


@pytest.fixture
def script_ytdlp(tmp_path, monkeypatch):
    """Script the fake yt-dlp for the rest of the test."""

    def write(**script) -> None:
        path = tmp_path / "fake-ytdlp-script.json"
        path.write_text(json.dumps(script), encoding="utf-8")
        monkeypatch.setenv("STB_FAKE_YTDLP", str(path))

    return write
