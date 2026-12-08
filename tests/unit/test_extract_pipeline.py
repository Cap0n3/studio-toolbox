"""The extraction pipeline, driven by hand: no Qt, no yt-dlp, no ffmpeg."""

import json
import os
import tempfile
from pathlib import Path

import pytest

from studio_toolbox.core.binaries import Binary
from studio_toolbox.core.failures import FailureKind
from studio_toolbox.core.formats import Quality, format_by_id
from studio_toolbox.core.jobs import (
    ItemFinished,
    ItemInfo,
    ItemStarted,
    ItemStatus,
    ProcessResult,
    ProcessSpec,
    Progress,
    Stage,
    StageChanged,
)
from studio_toolbox.tools.extract import pipeline as pipeline_module
from studio_toolbox.tools.extract.pipeline import ExtractRequest, extract_audio

URL = "https://example.com/watch?v=1"
FFMPEG_DIR = Path("/opt/homebrew/bin")


def ok(stdout: str = "") -> ProcessResult:
    return ProcessResult(started=True, exit_code=0, crashed=False, stdout=stdout)


def failed(stderr: str) -> ProcessResult:
    return ProcessResult(started=True, exit_code=1, crashed=False, stderr_tail=stderr)


def lookup_json(title="Video Title", duration=120, uploader="Some Channel", **extra) -> str:
    data = {"_type": "video", "id": "abc", "title": title, "duration": duration, **extra}
    if uploader is not None:
        data["uploader"] = uploader
    return json.dumps(data, ensure_ascii=False)


@pytest.fixture
def temp_root(tmp_path, monkeypatch):
    """Where the pipeline creates its work directory, so tests can see it go."""
    root = tmp_path / "system-temp"
    root.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(root))
    return root


@pytest.fixture
def out(tmp_path):
    folder = tmp_path / "out"
    folder.mkdir()
    return folder


def request(out, format_id="mp3", quality=Quality(bitrate_kbps=192), **kw) -> ExtractRequest:
    return ExtractRequest(
        url=kw.pop("url", URL),
        format=format_by_id(format_id),
        quality=quality,
        output_folder=out,
        ffmpeg_dir=FFMPEG_DIR,
        **kw,
    )


def to_spec(job, send=None):
    events = []
    yielded = job.send(send)
    while not isinstance(yielded, ProcessSpec):
        events.append(yielded)
        yielded = job.send(None)
    return events, yielded


def to_end(job, send) -> list:
    events = []
    try:
        yielded = job.send(send)
        while True:
            events.append(yielded)
            yielded = job.send(None)
    except StopIteration:
        return events


def arg_after(spec: ProcessSpec, option: str) -> str:
    return spec.args[spec.args.index(option) + 1]


def work_dir_of(spec: ProcessSpec) -> Path:
    return Path(arg_after(spec, "-a")).parent


def fake_download(spec: ProcessSpec, ext="webm") -> Path:
    path = Path(arg_after(spec, "-P")) / f"source.{ext}"
    path.write_bytes(b"downloaded audio")
    return path


def names(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.iterdir())


def run_to_convert(job, title="Video Title", **lookup):
    """Drive through lookup and download; return the ffmpeg spec and the events before it."""
    events, lookup_spec = to_spec(job)
    more, download_spec = to_spec(job, ok(lookup_json(title=title, **lookup)))
    fake_download(download_spec)
    even_more, convert_spec = to_spec(job, ok())
    return convert_spec, events + more + even_more


def failure_of(events):
    assert len(events) == 1 and isinstance(events[0], ItemFinished)
    outcome = events[0].outcome
    assert outcome.status is ItemStatus.FAILED and outcome.output_path is None
    return outcome.failure


# -- the whole sequence --------------------------------------------------------------


def test_successful_extraction_step_by_step(out, temp_root):
    job = extract_audio(request(out, details_header="yt-dlp 2026.08.19"))

    # 1. lookup: the URL travels in a file, not as an argument
    events, spec = to_spec(job)
    assert events == [ItemStarted(0), StageChanged(0, Stage.LOOKUP), Progress(0, None)]
    assert spec.binary is Binary.YTDLP and spec.capture_stdout is True
    work = work_dir_of(spec)
    assert work.parent == temp_root
    assert (work / "url.txt").read_text(encoding="utf-8") == URL + "\n"
    assert URL not in spec.args
    assert "--ignore-config" in spec.args and "--dump-single-json" in spec.args
    assert arg_after(spec, "--ffmpeg-location") == str(FFMPEG_DIR)

    # 2. title and duration, then download from the lookup's own answer
    answer = lookup_json()
    events, spec = to_spec(job, ok(answer))
    assert events == [
        ItemInfo(0, "Video Title", 120.0),
        StageChanged(0, Stage.DOWNLOAD),
        Progress(0, None),
    ]
    assert spec.binary is Binary.YTDLP and spec.capture_stdout is False
    assert arg_after(spec, "--load-info-json") == str(work / "info.json")
    assert (work / "info.json").read_text(encoding="utf-8") == answer
    assert arg_after(spec, "-P") == str(work)
    assert (work / "tags.txt").read_text(encoding="utf-8") == (
        ";FFMETADATA1\ntitle=Video Title\nartist=Some Channel\n"
    )
    progress_line = 'STB {"status": "downloading", "downloaded_bytes": 1, "total_bytes": 4}'
    assert spec.on_stdout_line(progress_line) == Progress(0, 0.25)
    assert spec.on_stdout_line('STB {"status": "downloading", "downloaded_bytes": 1}') == Progress(0, None)
    assert spec.on_stdout_line("[download] Destination: x") is None
    source = fake_download(spec)

    # 3. convert into a hidden partial file in the output folder
    events, spec = to_spec(job, ok())
    assert events == [StageChanged(0, Stage.CONVERT), Progress(0, 0.0)]
    assert spec.binary is Binary.FFMPEG
    partial = Path(spec.args[-1])
    assert partial.parent == out
    assert partial.name.startswith(".Video Title.") and partial.name.endswith(".partial.mp3")
    inputs = [spec.args[i + 1] for i, arg in enumerate(spec.args) if arg == "-i"]
    assert inputs == [str(source), str(work / "tags.txt")]
    assert arg_after(spec, "-map_metadata") == "1"
    assert "-metadata" not in spec.args
    assert spec.args[-5:-1] == ("-c:a", "libmp3lame", "-b:a", "192k")
    assert spec.on_stdout_line("out_time_us=60000000") == Progress(0, 0.5)
    partial.write_bytes(b"converted")

    # 4. done: only the final file remains, anywhere
    events = to_end(job, ok())
    assert len(events) == 1
    outcome = events[0].outcome
    assert outcome.status is ItemStatus.DONE
    assert outcome.output_path == out / "Video Title.mp3"
    assert names(out) == ["Video Title.mp3"]
    assert (out / "Video Title.mp3").read_bytes() == b"converted"
    assert names(temp_root) == []


@pytest.mark.parametrize(("format_id", "codec"), [("wav", "pcm_s16le"), ("flac", "flac"), ("aiff", "pcm_s16be")])
def test_lossless_formats_are_always_16_bit_at_the_source_rate(out, temp_root, format_id, codec):
    # Even if a quality with other values were passed in, extraction ignores it.
    job = extract_audio(request(out, format_id, Quality(sample_rate=48000, bit_depth=24)))
    spec, _ = run_to_convert(job)
    assert arg_after(spec, "-c:a") == codec
    assert "-ar" not in spec.args
    if format_id == "flac":
        assert arg_after(spec, "-sample_fmt") == "s16"
    job.close()


def test_file_name_comes_from_the_sanitised_title_and_tags_keep_the_original(out, temp_root):
    title = "AC/DC: Live = Café 한글; #1"
    job = extract_audio(request(out))
    spec, events = run_to_convert(job, title=title, uploader=None)
    assert ItemInfo(0, title, 120.0) in events
    tags = (work_dir(temp_root) / "tags.txt").read_text(encoding="utf-8")
    assert tags == ";FFMETADATA1\ntitle=AC/DC: Live \\= Café 한글\\; \\#1\n"  # no artist line
    Path(spec.args[-1]).write_bytes(b"converted")
    [finished] = to_end(job, ok())
    assert finished.outcome.output_path == out / "AC-DC- Live = Café 한글; #1.mp3"


def work_dir(temp_root: Path) -> Path:
    [work] = list(temp_root.iterdir())
    return work


def test_existing_file_is_not_replaced(out, temp_root):
    (out / "Video Title.mp3").write_bytes(b"first extraction")
    job = extract_audio(request(out))
    spec, _ = run_to_convert(job)
    Path(spec.args[-1]).write_bytes(b"second extraction")
    [finished] = to_end(job, ok())
    assert finished.outcome.output_path == out / "Video Title (1).mp3"
    assert (out / "Video Title.mp3").read_bytes() == b"first extraction"
    assert names(out) == ["Video Title (1).mp3", "Video Title.mp3"]


def test_unknown_duration_gives_indeterminate_convert_progress(out, temp_root):
    job = extract_audio(request(out))
    spec, events = run_to_convert(job, duration=None)
    assert events[-2:] == [StageChanged(0, Stage.CONVERT), Progress(0, None)]
    assert spec.on_stdout_line("out_time_us=60000000") is None
    job.close()


def test_extra_ytdlp_args_reach_both_calls(out, temp_root):
    job = extract_audio(request(out, ytdlp_extra_args=("--enable-file-urls",)))
    _, lookup = to_spec(job)
    _, download = to_spec(job, ok(lookup_json()))
    assert "--enable-file-urls" in lookup.args and "--enable-file-urls" in download.args
    job.close()


# -- cancel at every stage -------------------------------------------------------------


@pytest.mark.parametrize("stage", ["lookup", "download", "convert"])
def test_cancel_leaves_nothing_behind(out, temp_root, stage):
    (out / "earlier.mp3").write_bytes(b"from an earlier job")
    job = extract_audio(request(out))
    _, spec = to_spec(job)
    if stage in ("download", "convert"):
        _, spec = to_spec(job, ok(lookup_json()))
        (Path(arg_after(spec, "-P")) / "source.webm.part").write_bytes(b"half a download")
    if stage == "convert":
        fake_download(spec)
        _, spec = to_spec(job, ok())
        Path(spec.args[-1]).write_bytes(b"half converted")
    assert names(temp_root) != []

    job.close()  # what the runner does on cancel

    assert names(out) == ["earlier.mp3"]  # unchanged from before Start, hidden files included
    assert names(temp_root) == []


# -- failures ------------------------------------------------------------------------


def test_playlist_only_url_is_refused_after_the_lookup(out, temp_root, fixture_text):
    job = extract_audio(request(out))
    to_spec(job)
    failure = failure_of(to_end(job, ok(fixture_text("ytdlp/lookup_playlist.json"))))
    assert failure.kind is FailureKind.PLAYLIST_NOT_SUPPORTED
    assert "Playlists are not supported" in failure.message
    assert names(temp_root) == [] and names(out) == []


@pytest.mark.parametrize(
    ("fixture", "kind", "phrase"),
    [
        ("error_unsupported_url.txt", FailureKind.NO_VIDEO_FOUND, "No video was found at this address"),
        ("error_video_unavailable.txt", FailureKind.VIDEO_UNAVAILABLE, "not publicly available"),
        ("error_dns.txt", FailureKind.NETWORK, "connection failed"),
    ],
)
def test_lookup_failures_are_classified(out, temp_root, fixture_text, fixture, kind, phrase):
    job = extract_audio(request(out, details_header="yt-dlp 2026.08.19\ndeno: found"))
    to_spec(job)
    failure = failure_of(to_end(job, failed(fixture_text(f"ytdlp/{fixture}"))))
    assert failure.kind is kind
    assert phrase in failure.message
    # Details: versions, the command, and the raw output.
    assert failure.details.startswith("yt-dlp 2026.08.19\ndeno: found\nyt-dlp --ignore-config")
    assert "ERROR:" in failure.details
    assert names(temp_root) == [] and names(out) == []


def test_unrecognised_failure_suggests_updating_ytdlp(out, temp_root):
    job = extract_audio(request(out, details_header="yt-dlp 2026.08.19"))
    to_spec(job)
    failure = failure_of(to_end(job, failed("ERROR: [site] abc: Unable to extract player data")))
    assert failure.kind is FailureKind.UNRECOGNISED_YTDLP
    assert "brew upgrade yt-dlp" in failure.message
    assert "yt-dlp 2026.08.19" in failure.details  # the installed version is visible


def test_unrecognised_failure_without_deno_suggests_installing_deno(out, temp_root):
    job = extract_audio(request(out, deno_found=False))
    to_spec(job)
    failure = failure_of(to_end(job, failed("ERROR: [youtube] abc: Unable to extract player data")))
    assert failure.kind is FailureKind.UNRECOGNISED_YTDLP
    assert "brew install deno" in failure.message
    assert "brew upgrade yt-dlp" not in failure.message


def test_recognised_failure_without_deno_keeps_its_own_message(out, temp_root, fixture_text):
    job = extract_audio(request(out, deno_found=False))
    to_spec(job)
    failure = failure_of(to_end(job, failed(fixture_text("ytdlp/error_dns.txt"))))
    assert failure.kind is FailureKind.NETWORK
    assert "deno" not in failure.message


@pytest.mark.parametrize("stdout", ["null", "not json"])
def test_unreadable_lookup_answer_is_not_a_crash(out, temp_root, stdout):
    job = extract_audio(request(out))
    to_spec(job)
    failure = failure_of(to_end(job, ok(stdout)))
    assert failure.kind is FailureKind.UNRECOGNISED_YTDLP
    assert names(temp_root) == []


def test_download_failure_mid_way_removes_the_partial_download(out, temp_root):
    job = extract_audio(request(out))
    to_spec(job)
    _, spec = to_spec(job, ok(lookup_json()))
    (Path(arg_after(spec, "-P")) / "source.webm.part").write_bytes(b"half a download")
    stderr = "ERROR: unable to download video data: [Errno 54] Connection reset by peer"
    failure = failure_of(to_end(job, failed(stderr)))
    assert failure.kind is FailureKind.NETWORK
    assert "try again" in failure.message
    assert names(temp_root) == [] and names(out) == []


def test_disk_full_during_download_names_the_temporary_storage_not_the_output_folder(out, temp_root):
    job = extract_audio(request(out))
    to_spec(job)
    to_spec(job, ok(lookup_json()))
    stderr = "ERROR: unable to write data: [Errno 28] No space left on device"
    failure = failure_of(to_end(job, failed(stderr)))
    assert failure.kind is FailureKind.DISK_FULL
    assert "temporary storage (the system disk) is full" in failure.message
    assert "output folder" not in failure.message and str(out) not in failure.message


def test_disk_full_during_conversion_names_the_output_folder(out, temp_root, fixture_text):
    job = extract_audio(request(out))
    spec, _ = run_to_convert(job)
    Path(spec.args[-1]).write_bytes(b"half converted")
    failure = failure_of(to_end(job, failed(fixture_text("ffmpeg/error_disk_full.txt"))))
    assert failure.kind is FailureKind.DISK_FULL
    assert str(out) in failure.message and "is full" in failure.message
    assert "temporary" not in failure.message
    assert "ffmpeg -nostdin" in failure.details
    assert names(out) == [] and names(temp_root) == []


def test_read_only_output_folder_during_conversion_names_the_folder(out, temp_root, fixture_text):
    job = extract_audio(request(out))
    run_to_convert(job)
    stderr = fixture_text("ffmpeg/error_output_permission_denied.txt")
    failure = failure_of(to_end(job, failed(stderr)))
    assert failure.kind is FailureKind.NOT_WRITABLE
    assert str(out) in failure.message and "cannot be written to" in failure.message


def test_video_without_usable_audio(out, temp_root, fixture_text):
    job = extract_audio(request(out))
    run_to_convert(job)
    failure = failure_of(to_end(job, failed(fixture_text("ffmpeg/error_no_audio_stream.txt"))))
    assert failure.kind is FailureKind.UNSUPPORTED_INPUT
    assert "No audio" in failure.message


def test_download_that_saved_no_file(out, temp_root):
    job = extract_audio(request(out))
    to_spec(job)
    to_spec(job, ok(lookup_json()))
    failure = failure_of(to_end(job, ok()))
    assert failure.kind is FailureKind.UNRECOGNISED_YTDLP
    assert "saved no file" in failure.details


@pytest.mark.parametrize("binary_step", ["lookup", "convert"])
def test_missing_tool_is_named(out, temp_root, binary_step):
    not_started = ProcessResult(started=False, exit_code=-1, crashed=False)
    job = extract_audio(request(out))
    if binary_step == "lookup":
        to_spec(job)
        failure = failure_of(to_end(job, not_started))
        assert "brew install yt-dlp" in failure.message
    else:
        run_to_convert(job)
        failure = failure_of(to_end(job, not_started))
        assert "brew install ffmpeg" in failure.message
    assert failure.kind is FailureKind.TOOL_MISSING


def test_own_file_errors_are_reported_not_raised(out, temp_root, monkeypatch):
    def no_space(*args, **kwargs):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(pipeline_module.tempfile, "mkdtemp", no_space)
    events = list(extract_audio(request(out)))
    assert events[0] == ItemStarted(0)
    failure = failure_of(events[1:])
    assert failure.kind is FailureKind.DISK_FULL
    assert "temporary storage" in failure.message


def test_finalize_error_names_the_output_folder(out, temp_root, monkeypatch):
    def denied(*args, **kwargs):
        raise PermissionError(13, "Permission denied")

    job = extract_audio(request(out))
    spec, _ = run_to_convert(job)
    Path(spec.args[-1]).write_bytes(b"converted")
    monkeypatch.setattr(pipeline_module.outputs, "finalize", denied)
    failure = failure_of(to_end(job, ok()))
    assert failure.kind is FailureKind.NOT_WRITABLE
    assert str(out) in failure.message
    assert names(out) == [] and names(temp_root) == []


def test_the_work_directory_is_private_to_the_user(out, temp_root):
    job = extract_audio(request(out))
    to_spec(job)
    assert os.stat(work_dir(temp_root)).st_mode & 0o077 == 0
    job.close()
