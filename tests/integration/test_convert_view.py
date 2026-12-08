"""ConvertView end to end, offscreen, against the real ffmpeg and ffprobe (no network).

Run with: uv run pytest -m integration
"""

import os
import subprocess
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QSettings

from studio_toolbox.app.context import AppContext
from studio_toolbox.core.binaries import Binary, child_environment, locate
from studio_toolbox.runtime.binary_service import BinaryService
from studio_toolbox.runtime.job_runner import JobRunner
from studio_toolbox.tools.convert.view import ConvertView

FFMPEG = locate(Binary.FFMPEG, path_env=os.environ.get("PATH"))
FFPROBE = locate(Binary.FFPROBE, path_env=os.environ.get("PATH"))

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        FFMPEG is None or FFPROBE is None, reason="ffmpeg and ffprobe are not installed"
    ),
]

STATUS = 3


def ffmpeg(*args: str) -> None:
    result = subprocess.run(
        [str(FFMPEG), "-hide_banner", "-loglevel", "error", "-nostdin", *args],
        capture_output=True,
        text=True,
        env=child_environment(os.environ),
        timeout=120,
    )
    assert result.returncode == 0, result.stderr


def probe(path: Path) -> dict:
    result = subprocess.run(
        [str(FFPROBE), "-v", "error", "-of", "default=nw=1", "-show_entries",
         "stream=codec_name,codec_type,sample_rate,bits_per_raw_sample:format=duration:format_tags",
         str(path)],
        capture_output=True, text=True, timeout=60,
    )  # fmt: skip
    assert result.returncode == 0, result.stderr
    return dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)


def stream_types(path: Path) -> list[str]:
    result = subprocess.run(
        [str(FFPROBE), "-v", "error", "-show_entries", "stream=codec_type", "-of", "csv=p=0",
         str(path)],
        capture_output=True, text=True, timeout=60,
    )  # fmt: skip
    assert result.returncode == 0, result.stderr
    return sorted(result.stdout.split())


def sine(path: Path, *codec: str, seconds: float = 1.5, rate: int = 48000) -> Path:
    ffmpeg(
        "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}:sample_rate={rate}",
        "-metadata", "title=Test Tone", "-metadata", "artist=Tester", *codec, str(path),
    )  # fmt: skip
    return path


def ffmpeg_processes_writing_to(folder: Path) -> list[str]:
    listing = subprocess.run(["ps", "-axo", "pid=,command="], capture_output=True, text=True)
    return [line for line in listing.stdout.splitlines() if str(folder) in line]


@pytest.fixture
def context(qtbot, tmp_path):
    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    binaries = BinaryService(path_env=os.environ.get("PATH", ""))
    jobs = JobRunner(binaries)
    yield AppContext(binaries=binaries, jobs=jobs, settings=settings)
    jobs.shutdown()
    binaries.shutdown()


@pytest.fixture
def view(qtbot, context):
    view = ConvertView(context)
    qtbot.addWidget(view)
    view.show()
    yield view
    view._probes.shutdown()


@pytest.fixture
def music(tmp_path):
    folder = tmp_path / "music"
    folder.mkdir()
    return folder


def add(qtbot, view, *paths: Path) -> None:
    view.add_paths(paths)
    qtbot.waitUntil(lambda: not view._probes.is_busy, timeout=30_000)


def choose_format(view, format_id: str) -> None:
    view.picker.format_combo.setCurrentIndex(view.picker.format_combo.findData(format_id))


def run_to_end(qtbot, view) -> None:
    view.start_button.click()
    assert view.is_running
    qtbot.waitUntil(lambda: not view.is_running, timeout=60_000)


def column(view, index: int) -> list[str]:
    items = [view.file_list.topLevelItem(i) for i in range(view.file_list.topLevelItemCount())]
    return [item.text(index) for item in items]


def names(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.iterdir())  # includes hidden files


def test_multi_file_batch_converts_every_file(qtbot, view, music):
    wav24 = sine(music / "tone24.wav", "-c:a", "pcm_s24le")
    wav16 = sine(music / "tone16.wav", "-c:a", "pcm_s16le", rate=44100)
    mp3 = sine(music / "lossy.mp3", "-c:a", "libmp3lame", "-b:a", "128k")
    float_wav = sine(music / "float.wav", "-c:a", "pcm_f32le")
    add(qtbot, view, wav24, wav16, mp3, float_wav)
    assert column(view, 0) == ["tone24.wav", "tone16.wav", "lossy.mp3", "float.wav"]
    assert column(view, 1) == ["0:02"] * 4
    assert column(view, 2) == ["WAV", "WAV", "MP3", "WAV"]

    choose_format(view, "flac")  # defaults: same as source for rate and depth
    run_to_end(qtbot, view)

    assert column(view, STATUS) == [
        "Done: tone24.flac",
        "Done: tone16.flac",
        "Done: lossy.flac",
        "Done: float.flac",
    ]
    assert view.status_label.text() == "4 converted"
    assert not view.message_view.isVisible()
    assert names(music) == sorted(
        ["tone24.wav", "tone16.wav", "lossy.mp3", "float.wav"]
        + ["tone24.flac", "tone16.flac", "lossy.flac", "float.flac"]
    )
    # The C2 checks for "same as source".
    expected = {
        "tone24.flac": ("48000", "24"),
        "tone16.flac": ("44100", "16"),
        "lossy.flac": ("48000", "16"),  # lossy source
        "float.flac": ("48000", "16"),  # floating-point source
    }
    for name, (rate, depth) in expected.items():
        info = probe(music / name)
        assert (info["codec_name"], info["sample_rate"], info["bits_per_raw_sample"]) == (
            "flac",
            rate,
            depth,
        ), name
        assert float(info["duration"]) == pytest.approx(1.5, abs=0.15)
        assert (info["TAG:title"], info["TAG:artist"]) == ("Test Tone", "Tester")


def test_mp3_at_192_into_a_chosen_folder(qtbot, view, tmp_path, music):
    out = tmp_path / "out"
    out.mkdir()
    add(qtbot, view, sine(music / "take1.wav", "-c:a", "pcm_s16le", seconds=3))
    choose_format(view, "mp3")
    view.picker.bitrate_combo.setCurrentIndex(view.picker.bitrate_combo.findData(192))
    view.folder_field.set_folder(out)
    view.chosen_folder_radio.click()
    run_to_end(qtbot, view)

    assert names(out) == ["take1.mp3"]
    assert names(music) == ["take1.wav"]
    listing = subprocess.run(
        [str(FFPROBE), "-v", "error", "-show_entries", "stream=bit_rate", "-of", "csv=p=0",
         str(out / "take1.mp3")],
        capture_output=True, text=True,
    )  # fmt: skip
    assert int(listing.stdout.strip()) == pytest.approx(192_000, rel=0.1)


def test_cancel_mid_batch_leaves_no_partial_file_and_no_process(qtbot, view, context, music):
    short = sine(music / "short.wav", "-c:a", "pcm_s16le")
    # Three hours of silence: tiny as FLAC, but long enough to still be encoding at cancel time.
    long = music / "long.flac"
    ffmpeg("-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo", "-t", "10800", "-c:a", "flac", str(long))
    last = sine(music / "last.wav", "-c:a", "pcm_s16le")
    add(qtbot, view, short, long, last)
    assert column(view, 1) == ["0:02", "3:00:00", "0:02"]
    choose_format(view, "mp3")

    view.start_button.click()
    qtbot.waitUntil(lambda: column(view, STATUS)[1].startswith("Converting "), timeout=30_000)
    qtbot.waitUntil(lambda: column(view, STATUS)[1] != "Converting 0%", timeout=30_000)
    assert column(view, STATUS)[0] == "Done: short.mp3"
    assert any(".partial." in name for name in names(music))  # being written right now
    assert ffmpeg_processes_writing_to(music)

    started = time.monotonic()
    view.cancel_button.click()
    qtbot.waitUntil(lambda: not view.is_running, timeout=5000)
    assert time.monotonic() - started < 2.0

    assert column(view, STATUS) == ["Done: short.mp3", "Cancelled", "Cancelled"]
    assert view.status_label.text() == "1 converted, 2 cancelled"
    # Hidden files included: only the sources and the file finished before the cancel.
    assert names(music) == ["last.wav", "long.flac", "short.mp3", "short.wav"]
    qtbot.waitUntil(lambda: not ffmpeg_processes_writing_to(music), timeout=2000)

    # Quitting afterwards finds nothing left to stop, and the app can run a new job.
    context.jobs.shutdown()
    view.file_list.setCurrentItem(view.file_list.topLevelItem(1))
    view.remove_button.click()
    run_to_end(qtbot, view)
    assert column(view, STATUS) == ["Done: short (1).mp3", "Done: last.mp3"]


def test_name_conflict_is_renamed_and_the_source_is_untouched(qtbot, view, music):
    source = sine(music / "a.mp3", "-c:a", "libmp3lame", "-b:a", "128k")
    original = source.read_bytes()
    add(qtbot, view, source)
    choose_format(view, "mp3")  # same format, same folder

    run_to_end(qtbot, view)
    assert column(view, STATUS) == ["Done: a (1).mp3"]
    first_result = (music / "a (1).mp3").read_bytes()
    run_to_end(qtbot, view)
    assert column(view, STATUS) == ["Done: a (2).mp3"]

    assert names(music) == ["a (1).mp3", "a (2).mp3", "a.mp3"]
    assert source.read_bytes() == original  # byte-identical
    assert (music / "a (1).mp3").read_bytes() == first_result  # nor was the earlier result
    assert probe(music / "a (2).mp3")["codec_name"] == "mp3"


def test_unsupported_files_are_skipped_with_one_message(qtbot, view, music):
    good = sine(music / "good.wav", "-c:a", "pcm_s16le")
    text = music / "notes.txt"
    text.write_text("these are not samples")
    fake_wav = music / "broken.wav"
    fake_wav.write_bytes(b"RIFF this is not really a wave file")
    silent = music / "silent.mp4"
    ffmpeg("-f", "lavfi", "-i", "color=c=black:s=64x64:d=1", "-c:v", "mpeg4", str(silent))

    add(qtbot, view, music)  # the folder, as dropped from Finder

    assert column(view, 0) == ["good.wav"]
    message = view.message_view.message_label.text()
    assert message.startswith("3 files were not added.")
    for name in ("notes.txt", "broken.wav", "silent.mp4"):
        assert name in message
    assert "silent.mp4: No audio was found in the file." in message

    run_to_end(qtbot, view)
    assert column(view, STATUS) == ["Done: good.mp3"]
    assert good.exists()


def test_video_file_is_accepted_and_tags_survive_without_cover_art(qtbot, view, music):
    cover = music / "cover.png"
    ffmpeg("-f", "lavfi", "-i", "color=c=red:s=32x32", "-frames:v", "1", str(cover))
    plain = sine(music / "plain.mp3", "-c:a", "libmp3lame", "-metadata", "album=Fixtures")
    with_cover = music / "song.mp3"
    ffmpeg("-i", str(plain), "-i", str(cover), "-map", "0:a", "-map", "1:v", "-c:a", "copy",
           "-disposition:v", "attached_pic", str(with_cover))  # fmt: skip
    video = music / "clip.mp4"
    ffmpeg("-f", "lavfi", "-i", "sine=frequency=440:duration=1", "-f", "lavfi", "-i",
           "color=c=black:s=64x64:d=1", "-c:a", "aac", "-c:v", "mpeg4", "-shortest", str(video))  # fmt: skip
    assert stream_types(with_cover) == ["audio", "video"]  # the source really has a cover

    add(qtbot, view, with_cover, video)
    assert column(view, 0) == ["song.mp3", "clip.mp4"]
    choose_format(view, "m4a")
    run_to_end(qtbot, view)

    assert column(view, STATUS) == ["Done: song.m4a", "Done: clip.m4a"]
    for name in ("song.m4a", "clip.m4a"):
        assert stream_types(music / name) == ["audio"], name  # no cover image, no video
    tags = probe(music / "song.m4a")
    assert (tags["TAG:title"], tags["TAG:artist"], tags["TAG:album"]) == (
        "Test Tone",
        "Tester",
        "Fixtures",
    )
