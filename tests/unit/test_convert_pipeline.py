"""The conversion pipeline, driven by hand: no Qt, no ffmpeg."""

from pathlib import Path

import pytest

from studio_toolbox.core.binaries import Binary
from studio_toolbox.core.failures import FailureKind
from studio_toolbox.core.formats import Quality, format_by_id
from studio_toolbox.core.jobs import (
    ItemFinished,
    ItemStarted,
    ItemStatus,
    ProcessResult,
    ProcessSpec,
    Progress,
)
from studio_toolbox.core.media import MediaInfo
from studio_toolbox.tools.convert.pipeline import (
    ConvertItem,
    ConvertRequest,
    convert_batch,
    destination_folder,
)

OK = ProcessResult(started=True, exit_code=0, crashed=False)


def failed(stderr: str) -> ProcessResult:
    return ProcessResult(started=True, exit_code=1, crashed=False, stderr_tail=stderr)


def media(duration_s=10.0, bit_depth=24) -> MediaInfo:
    return MediaInfo(duration_s, "wav", "pcm_s24le", 48000, 2, bit_depth, False)


def source(folder: Path, name: str) -> Path:
    path = folder / name
    path.write_bytes(b"source audio")
    return path


def request(items, format_id="mp3", quality=Quality(bitrate_kbps=192), output_folder=None, **kw):
    return ConvertRequest(
        items=tuple(items),
        format=format_by_id(format_id),
        quality=quality,
        output_folder=output_folder,
        **kw,
    )


def to_spec(job, send=None) -> tuple[list, ProcessSpec]:
    """Advance to the next ProcessSpec; return the events seen on the way and the spec."""
    events = []
    yielded = job.send(send)
    while not isinstance(yielded, ProcessSpec):
        events.append(yielded)
        yielded = job.send(None)
    return events, yielded


def to_end(job, send) -> list:
    """Send a result and collect everything until the pipeline ends."""
    events = []
    try:
        yielded = job.send(send)
        while True:
            events.append(yielded)
            yielded = job.send(None)
    except StopIteration:
        return events


def partial_of(spec: ProcessSpec) -> Path:
    return Path(spec.args[-1])


def write_output(spec: ProcessSpec, content: bytes = b"converted") -> None:
    """What a successful ffmpeg run leaves behind."""
    partial_of(spec).write_bytes(content)


def visible_and_hidden(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.iterdir())


def test_one_file_is_converted_next_to_its_source(tmp_path):
    item = ConvertItem(source(tmp_path, "take1.wav"), media())
    job = convert_batch(request([item]))

    events, spec = to_spec(job)
    assert events == [ItemStarted(0), Progress(0, 0.0)]
    assert spec.binary is Binary.FFMPEG
    assert spec.capture_stdout is False
    partial = partial_of(spec)
    assert partial.parent == tmp_path
    assert partial.name.startswith(".take1.") and partial.name.endswith(".partial.mp3")
    assert "-i" in spec.args and spec.args[spec.args.index("-i") + 1] == str(item.source)
    assert spec.args[-5:-1] == ("-c:a", "libmp3lame", "-b:a", "192k")

    write_output(spec)
    events = to_end(job, OK)

    assert len(events) == 1
    finished = events[0]
    assert isinstance(finished, ItemFinished) and finished.item == 0
    assert finished.outcome.status is ItemStatus.DONE
    assert finished.outcome.output_path == tmp_path / "take1.mp3"
    assert (tmp_path / "take1.mp3").read_bytes() == b"converted"
    assert visible_and_hidden(tmp_path) == ["take1.mp3", "take1.wav"]


def test_progress_lines_become_fractions_of_the_probed_duration(tmp_path):
    job = convert_batch(request([ConvertItem(source(tmp_path, "a.wav"), media(duration_s=8.0))]))
    _, spec = to_spec(job)
    parse = spec.on_stdout_line
    assert parse("out_time_us=2000000") == Progress(0, 0.25)
    assert parse("out_time_us=9000000") == Progress(0, 1.0)
    assert parse("out_time_us=N/A") is None
    assert parse("progress=continue") is None
    job.close()


@pytest.mark.parametrize("item_media", [None, media(duration_s=None)])
def test_unknown_duration_gives_indeterminate_progress(tmp_path, item_media):
    job = convert_batch(request([ConvertItem(source(tmp_path, "a.wav"), item_media)]))
    events, spec = to_spec(job)
    assert events == [ItemStarted(0), Progress(0, None)]
    assert spec.on_stdout_line("out_time_us=2000000") is None  # never a made-up number
    job.close()


def test_same_as_source_quality_uses_the_probed_media(tmp_path):
    item = ConvertItem(source(tmp_path, "a.wav"), media(bit_depth=24))
    job = convert_batch(request([item], format_id="wav", quality=Quality()))
    _, spec = to_spec(job)
    assert spec.args[-3:-1] == ("-c:a", "pcm_s24le")
    job.close()


def test_chosen_output_folder(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    item = ConvertItem(source(tmp_path, "take1.wav"), media())
    job = convert_batch(request([item], format_id="flac", quality=Quality(), output_folder=out))
    _, spec = to_spec(job)
    assert partial_of(spec).parent == out
    write_output(spec)
    [finished] = to_end(job, OK)
    assert finished.outcome.output_path == out / "take1.flac"
    assert visible_and_hidden(out) == ["take1.flac"]
    assert visible_and_hidden(tmp_path) == ["out", "take1.wav"]


def test_destination_folder():
    item = ConvertItem(Path("/music/a.wav"), None)
    assert destination_folder(item, None) == Path("/music")
    assert destination_folder(item, Path("/out")) == Path("/out")


def test_existing_files_are_never_replaced_including_the_source(tmp_path):
    original = source(tmp_path, "a.mp3")
    (tmp_path / "a (1).mp3").write_bytes(b"earlier result")
    job = convert_batch(request([ConvertItem(original, media())]))
    _, spec = to_spec(job)
    assert partial_of(spec) != original
    write_output(spec)
    [finished] = to_end(job, OK)

    assert finished.outcome.output_path == tmp_path / "a (2).mp3"
    assert original.read_bytes() == b"source audio"
    assert (tmp_path / "a (1).mp3").read_bytes() == b"earlier result"
    assert visible_and_hidden(tmp_path) == ["a (1).mp3", "a (2).mp3", "a.mp3"]


def test_files_are_converted_in_order_and_a_bad_file_does_not_stop_the_batch(tmp_path, fixture_text):
    items = [ConvertItem(source(tmp_path, f"{name}.wav"), media()) for name in "abc"]
    job = convert_batch(request(items, ffmpeg_version="ffmpeg version 9.1"))

    events, spec = to_spec(job)
    assert events[0] == ItemStarted(0)
    write_output(spec)

    events, spec = to_spec(job, OK)
    assert events[0].outcome.status is ItemStatus.DONE
    assert events[1] == ItemStarted(1)
    partial_of(spec).write_bytes(b"half written")  # ffmpeg got somewhere before failing

    events, spec = to_spec(job, failed(fixture_text("ffmpeg/error_invalid_data.txt")))
    failure = events[0].outcome.failure
    assert events[0].item == 1
    assert events[0].outcome.status is ItemStatus.FAILED
    assert events[0].outcome.output_path is None
    assert failure.kind is FailureKind.UNSUPPORTED_INPUT
    assert "Invalid data found" in failure.details
    assert "ffmpeg version 9.1" in failure.details
    assert "ffmpeg -nostdin" in failure.details and "b.wav" in failure.details  # the command
    assert events[1] == ItemStarted(2)
    write_output(spec)

    [finished] = to_end(job, OK)
    assert finished.item == 2 and finished.outcome.status is ItemStatus.DONE
    assert visible_and_hidden(tmp_path) == ["a.mp3", "a.wav", "b.wav", "c.mp3", "c.wav"]


@pytest.mark.parametrize(
    ("fixture", "kind"),
    [
        ("error_disk_full.txt", FailureKind.DISK_FULL),
        ("error_output_permission_denied.txt", FailureKind.NOT_WRITABLE),
    ],
)
def test_failure_that_would_repeat_stops_the_batch(tmp_path, fixture_text, fixture, kind):
    items = [ConvertItem(source(tmp_path, f"{name}.wav"), media()) for name in "abc"]
    job = convert_batch(request(items))
    _, spec = to_spec(job)
    partial_of(spec).write_bytes(b"half written")

    events = to_end(job, failed(fixture_text(f"ffmpeg/{fixture}")))

    assert len(events) == 1  # no ItemStarted for the remaining files
    assert events[0].outcome.failure.kind is kind
    assert visible_and_hidden(tmp_path) == ["a.wav", "b.wav", "c.wav"]


def test_missing_ffmpeg_stops_the_batch(tmp_path):
    items = [ConvertItem(source(tmp_path, f"{name}.wav"), media()) for name in "ab"]
    job = convert_batch(request(items))
    to_spec(job)
    events = to_end(job, ProcessResult(started=False, exit_code=-1, crashed=False))
    assert [e.outcome.failure.kind for e in events] == [FailureKind.TOOL_MISSING]


def test_cancel_removes_the_partial_file_and_keeps_finished_files(tmp_path):
    items = [ConvertItem(source(tmp_path, f"{name}.wav"), media()) for name in "ab"]
    job = convert_batch(request(items))
    _, spec = to_spec(job)
    write_output(spec)
    _, spec = to_spec(job, OK)
    partial_of(spec).write_bytes(b"half written")
    assert len(visible_and_hidden(tmp_path)) == 4

    job.close()  # what the runner does on cancel

    assert visible_and_hidden(tmp_path) == ["a.mp3", "a.wav", "b.wav"]


def test_cancel_before_ffmpeg_wrote_anything(tmp_path):
    job = convert_batch(request([ConvertItem(source(tmp_path, "a.wav"), media())]))
    to_spec(job)
    job.close()
    assert visible_and_hidden(tmp_path) == ["a.wav"]


def test_output_that_cannot_be_claimed_fails_the_file_and_leaves_nothing(tmp_path):
    # ffmpeg reports success but wrote nothing: finalize has no file to claim.
    job = convert_batch(request([ConvertItem(source(tmp_path, "a.wav"), media())]))
    to_spec(job)
    [finished] = to_end(job, OK)
    assert finished.outcome.status is ItemStatus.FAILED
    assert finished.outcome.failure.kind is FailureKind.UNRECOGNISED
    assert "FileNotFoundError" in finished.outcome.failure.details
    assert visible_and_hidden(tmp_path) == ["a.wav"]


def test_empty_request_ends_immediately():
    assert list(convert_batch(request([]))) == []
