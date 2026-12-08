"""The command builders against the real ffmpeg and ffprobe (no network).

Skipped when the tools are not installed. Run with: uv run pytest -m integration
"""

import json
import os
import subprocess
from pathlib import Path

import pytest

from studio_toolbox.core.binaries import Binary, child_environment, locate
from studio_toolbox.core.failures import FailureKind, classify_ffmpeg
from studio_toolbox.core.ffmpeg import convert_args, parse_progress_line, probe_args
from studio_toolbox.core.formats import FORMATS, Quality, format_by_id
from studio_toolbox.core.jobs import ProcessResult
from studio_toolbox.core.media import MediaInfo, ProbeError, parse_ffprobe_json
from studio_toolbox.core.outputs import ConflictPolicy, finalize, partial_path

FFMPEG = locate(Binary.FFMPEG, path_env=os.environ.get("PATH"))
FFPROBE = locate(Binary.FFPROBE, path_env=os.environ.get("PATH"))

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        FFMPEG is None or FFPROBE is None, reason="ffmpeg and ffprobe are not installed"
    ),
]

TAGS = {"title": "Test Tone", "artist": "Tester", "album": "Fixtures"}


def run(binary: Path, args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        [str(binary), *args],
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        env=child_environment(os.environ),
        timeout=60,
    )


def probe_raw(path: Path) -> dict:
    result = run(FFPROBE, probe_args(path))
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def probe(path: Path) -> MediaInfo:
    return parse_ffprobe_json(json.dumps(probe_raw(path)))


def convert(source: Path, folder: Path, format_id: str, quality: Quality = Quality()) -> Path:
    """Convert the way the conversion pipeline will: probe, partial file, finalize."""
    fmt = format_by_id(format_id)
    partial = partial_path(folder, source.stem, fmt.extension)
    result = run(FFMPEG, convert_args(source, partial, fmt, quality, probe(source)))
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""  # with -loglevel error, stderr carries only real errors
    return finalize(partial, folder, source.stem, fmt.extension, ConflictPolicy.KEEP_BOTH)


def make_sine(path: Path, codec_options: list[str], sample_rate: int = 48000) -> Path:
    args = ["-hide_banner", "-loglevel", "error", "-nostdin"]
    args += ["-f", "lavfi", "-i", f"sine=frequency=440:duration=2:sample_rate={sample_rate}"]
    for key, value in TAGS.items():
        args += ["-metadata", f"{key}={value}"]
    result = run(FFMPEG, [*args, *codec_options, str(path)])
    assert result.returncode == 0, result.stderr
    return path


@pytest.fixture(scope="module")
def sources(tmp_path_factory) -> Path:
    return tmp_path_factory.mktemp("sources")


@pytest.fixture(scope="module")
def wav_24bit(sources) -> Path:
    return make_sine(sources / "tone24.wav", ["-c:a", "pcm_s24le"])


@pytest.fixture(scope="module")
def wav_16bit(sources) -> Path:
    return make_sine(sources / "tone16.wav", ["-c:a", "pcm_s16le"], sample_rate=44100)


@pytest.fixture(scope="module")
def mp3_source(sources) -> Path:
    return make_sine(sources / "a.mp3", ["-c:a", "libmp3lame", "-b:a", "128k"])


EXPECTED_CODEC = {
    "mp3": "mp3",
    "m4a": "aac",
    "wav": "pcm_s24le",
    "flac": "flac",
    "aiff": "pcm_s24be",
}


@pytest.mark.parametrize("format_id", [fmt.id for fmt in FORMATS])
def test_convert_to_each_format_with_defaults(wav_24bit, tmp_path, format_id):
    output = convert(wav_24bit, tmp_path, format_id)

    assert output == tmp_path / f"tone24.{format_by_id(format_id).extension}"
    assert [p.name for p in tmp_path.iterdir()] == [output.name]  # no partial left
    info = probe(output)
    assert info.codec == EXPECTED_CODEC[format_id]
    assert info.sample_rate == 48000
    assert info.channels == 1  # channel layout as in the source
    assert info.duration_s == pytest.approx(2.0, abs=0.15)


@pytest.mark.parametrize("format_id", ["wav", "flac", "aiff"])
def test_same_as_source_keeps_24_bit(wav_24bit, tmp_path, format_id):
    info = probe(convert(wav_24bit, tmp_path, format_id))
    assert (info.bit_depth, info.sample_rate, info.is_float) == (24, 48000, False)


@pytest.mark.parametrize("format_id", ["wav", "flac", "aiff"])
def test_same_as_source_keeps_16_bit(wav_16bit, tmp_path, format_id):
    info = probe(convert(wav_16bit, tmp_path, format_id))
    assert (info.bit_depth, info.sample_rate) == (16, 44100)


@pytest.mark.parametrize("format_id", ["wav", "flac", "aiff"])
def test_lossy_source_gives_16_bit_lossless_output(mp3_source, tmp_path, format_id):
    info = probe(convert(mp3_source, tmp_path, format_id))
    assert (info.bit_depth, info.sample_rate, info.is_float) == (16, 48000, False)


@pytest.mark.parametrize("format_id", ["wav", "flac", "aiff"])
def test_explicit_sample_rate_and_bit_depth(wav_24bit, tmp_path, format_id):
    quality = Quality(sample_rate=44100, bit_depth=16)
    info = probe(convert(wav_24bit, tmp_path, format_id, quality))
    assert (info.bit_depth, info.sample_rate) == (16, 44100)


def test_16_bit_source_can_be_raised_to_24_bit(wav_16bit, tmp_path):
    info = probe(convert(wav_16bit, tmp_path, "flac", Quality(bit_depth=24)))
    assert info.bit_depth == 24


@pytest.mark.parametrize(
    ("format_id", "bitrate"), [("mp3", 192), ("mp3", 320), ("m4a", 128), ("m4a", 256)]
)
def test_lossy_bitrate_is_about_what_was_asked_for(wav_24bit, tmp_path, format_id, bitrate):
    output = convert(wav_24bit, tmp_path, format_id, Quality(bitrate_kbps=bitrate))
    stream = probe_raw(output)["streams"][0]
    assert int(stream["bit_rate"]) == pytest.approx(bitrate * 1000, rel=0.15)


@pytest.mark.parametrize("format_id", [fmt.id for fmt in FORMATS])
def test_text_tags_are_carried_over(wav_24bit, tmp_path, format_id):
    tags = probe_raw(convert(wav_24bit, tmp_path, format_id))["format"]["tags"]
    assert {key: tags.get(key) for key in TAGS} == TAGS


def test_cover_art_is_dropped_and_only_audio_is_kept(mp3_source, sources, tmp_path):
    cover = sources / "cover.png"
    result = run(
        FFMPEG,
        ["-loglevel", "error", "-f", "lavfi", "-i", "color=c=red:s=32x32", "-frames:v", "1", str(cover)],
    )  # fmt: skip
    assert result.returncode == 0, result.stderr
    with_cover = sources / "with_cover.mp3"
    result = run(
        FFMPEG,
        ["-loglevel", "error", "-i", str(mp3_source), "-i", str(cover), "-map", "0:a", "-map", "1:v",
         "-c:a", "copy", "-disposition:v", "attached_pic", str(with_cover)],
    )  # fmt: skip
    assert result.returncode == 0, result.stderr
    all_streams = run(FFPROBE, ["-v", "error", "-show_entries", "stream=codec_type", str(with_cover)])
    assert "codec_type=video" in all_streams.stdout  # the source really has cover art

    for format_id in ("mp3", "m4a", "flac"):
        output = convert(with_cover, tmp_path, format_id)
        streams = run(FFPROBE, ["-v", "error", "-show_entries", "stream=codec_type", str(output)])
        assert "codec_type=audio" in streams.stdout
        assert "codec_type=video" not in streams.stdout
        assert probe_raw(output)["format"]["tags"]["title"] == TAGS["title"]


def test_video_file_is_converted_from_its_audio(sources, tmp_path):
    video = sources / "clip.mp4"
    result = run(
        FFMPEG,
        ["-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=1",
         "-f", "lavfi", "-i", "color=c=black:s=64x64:d=1", "-c:a", "aac", "-c:v", "mpeg4",
         "-shortest", str(video)],
    )  # fmt: skip
    assert result.returncode == 0, result.stderr
    assert probe(video).codec == "aac"
    assert probe(convert(video, tmp_path, "mp3")).codec == "mp3"


def test_same_format_same_folder_never_touches_the_source(mp3_source, tmp_path):
    source = tmp_path / "a.mp3"
    source.write_bytes(mp3_source.read_bytes())
    original = source.read_bytes()

    first = convert(source, tmp_path, "mp3")
    second = convert(source, tmp_path, "mp3")

    assert first == tmp_path / "a (1).mp3"
    assert second == tmp_path / "a (2).mp3"
    assert source.read_bytes() == original
    assert sorted(p.name for p in tmp_path.iterdir()) == ["a (1).mp3", "a (2).mp3", "a.mp3"]


def test_awkward_file_names(wav_16bit, tmp_path):
    source = tmp_path / "-dash: 100% “quoted” ünï & more.wav"
    source.write_bytes(wav_16bit.read_bytes())
    output = convert(source, tmp_path, "flac")
    assert output.name == "-dash: 100% “quoted” ünï & more.flac"
    assert probe(output).codec == "flac"


def test_progress_lines_reach_the_end_of_the_file(wav_24bit, tmp_path):
    fmt = format_by_id("mp3")
    partial = partial_path(tmp_path, "tone", fmt.extension)
    result = run(FFMPEG, convert_args(wav_24bit, partial, fmt, Quality(), probe(wav_24bit)))
    assert result.returncode == 0, result.stderr
    lines = result.stdout.splitlines()
    positions = [p for p in map(parse_progress_line, lines) if p is not None]
    assert positions[-1] == pytest.approx(2.0, abs=0.15)
    assert lines[-1] == "progress=end"


def test_ffprobe_rejects_a_file_that_is_not_audio(tmp_path):
    not_audio = tmp_path / "notes.wav"
    not_audio.write_text("this is not audio at all")
    result = run(FFPROBE, probe_args(not_audio))
    with pytest.raises(ProbeError):
        parse_ffprobe_json(result.stdout)


def test_ffprobe_finds_no_audio_in_a_silent_video(sources):
    video = sources / "silent.mp4"
    result = run(
        FFMPEG,
        ["-loglevel", "error", "-f", "lavfi", "-i", "color=c=black:s=64x64:d=1", "-c:v", "mpeg4",
         str(video)],
    )  # fmt: skip
    assert result.returncode == 0, result.stderr
    with pytest.raises(ProbeError, match="No audio"):
        parse_ffprobe_json(run(FFPROBE, probe_args(video)).stdout)


def classify(result: subprocess.CompletedProcess):
    assert result.returncode != 0
    return classify_ffmpeg(
        ProcessResult(
            started=True, exit_code=result.returncode, crashed=False, stderr_tail=result.stderr
        )
    )


def test_corrupt_input_is_classified_as_unsupported(tmp_path):
    corrupt = tmp_path / "corrupt.wav"
    corrupt.write_text("this is not audio at all")
    fmt = format_by_id("mp3")
    partial = partial_path(tmp_path, "corrupt", fmt.extension)
    failure = classify(run(FFMPEG, convert_args(corrupt, partial, fmt, Quality(), None)))
    assert failure.kind is FailureKind.UNSUPPORTED_INPUT
    assert failure.stops_batch is False


@pytest.mark.skipif(os.geteuid() == 0, reason="root can write anywhere")
def test_read_only_destination_is_classified_as_not_writable(wav_16bit, tmp_path):
    folder = tmp_path / "read-only"
    folder.mkdir()
    folder.chmod(0o555)
    fmt = format_by_id("mp3")
    partial = partial_path(folder, "tone", fmt.extension)
    try:
        result = run(FFMPEG, convert_args(wav_16bit, partial, fmt, Quality(), None))
    finally:
        folder.chmod(0o755)
    failure = classify(result)
    assert failure.kind is FailureKind.NOT_WRITABLE
    assert failure.stops_batch is True


def test_ffmpeg_refuses_to_overwrite_an_existing_output(wav_16bit, tmp_path):
    existing = tmp_path / "existing.mp3"
    existing.write_bytes(b"keep me")
    result = run(FFMPEG, convert_args(wav_16bit, existing, format_by_id("mp3"), Quality(), None))
    assert result.returncode != 0
    assert existing.read_bytes() == b"keep me"
