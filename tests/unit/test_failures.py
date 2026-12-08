import errno

import pytest

from studio_toolbox.core.binaries import Binary
from studio_toolbox.core.failures import (
    FailureKind,
    classify_ffmpeg,
    classify_ytdlp,
    from_oserror,
    make_failure,
    tool_missing,
)
from studio_toolbox.core.jobs import ProcessResult


def failed(stderr: str, exit_code: int = 1) -> ProcessResult:
    return ProcessResult(started=True, exit_code=exit_code, crashed=False, stderr_tail=stderr)


@pytest.mark.parametrize(
    ("fixture", "kind", "stops_batch"),
    [
        ("error_disk_full.txt", FailureKind.DISK_FULL, True),
        ("error_output_permission_denied.txt", FailureKind.NOT_WRITABLE, True),
        ("error_invalid_data.txt", FailureKind.UNSUPPORTED_INPUT, False),
        ("error_input_missing.txt", FailureKind.UNSUPPORTED_INPUT, False),
        # An unreadable source is that file's problem, not the output folder's.
        ("error_input_permission_denied.txt", FailureKind.UNSUPPORTED_INPUT, False),
        ("error_no_audio_stream.txt", FailureKind.UNSUPPORTED_INPUT, False),
    ],
)
def test_classify_ffmpeg_from_captured_output(fixture_text, fixture, kind, stops_batch):
    stderr = fixture_text(f"ffmpeg/{fixture}")
    failure = classify_ffmpeg(failed(stderr, exit_code=228), "ffmpeg 9.1")
    assert failure.kind is kind
    assert failure.stops_batch is stops_batch
    assert failure.message
    assert stderr.strip() in failure.details


@pytest.mark.parametrize(
    ("stderr", "kind"),
    [
        ("av_interleaved_write_frame(): Read-only file system", FailureKind.NOT_WRITABLE),
        ("OSError: [Errno 28] No space left on device", FailureKind.DISK_FULL),
        ("[Errno 13] somewhere", FailureKind.NOT_WRITABLE),
        ("Output file #0 does not contain any stream", FailureKind.UNSUPPORTED_INPUT),
    ],
)
def test_classify_ffmpeg_other_rules(stderr, kind):
    assert classify_ffmpeg(failed(stderr)).kind is kind


def test_disk_full_wins_over_other_evidence():
    stderr = "Error opening input: whatever\nPermission denied\nNo space left on device"
    assert classify_ffmpeg(failed(stderr)).kind is FailureKind.DISK_FULL


def test_unmatched_output_is_unrecognised_with_full_details():
    failure = classify_ffmpeg(
        failed("Something nobody anticipated", exit_code=7), "ffmpeg -i in.wav out.mp3"
    )
    assert failure.kind is FailureKind.UNRECOGNISED
    assert failure.stops_batch is False
    assert failure.message
    assert failure.details == (
        "ffmpeg -i in.wav out.mp3\n\nExit code 7.\n\nSomething nobody anticipated"
    )


def test_empty_output_still_gives_a_message_and_details():
    failure = classify_ffmpeg(failed("", exit_code=1))
    assert failure.kind is FailureKind.UNRECOGNISED
    assert failure.message
    assert failure.details == "Exit code 1."


def test_crash_is_reported_in_details():
    result = ProcessResult(started=True, exit_code=11, crashed=True, stderr_tail="")
    failure = classify_ffmpeg(result)
    assert failure.kind is FailureKind.UNRECOGNISED
    assert "ended abnormally" in failure.details


def test_process_that_did_not_start_is_tool_missing():
    result = ProcessResult(started=False, exit_code=-1, crashed=False)
    failure = classify_ffmpeg(result)
    assert failure.kind is FailureKind.TOOL_MISSING
    assert failure.stops_batch is True
    assert "brew install ffmpeg" in failure.message
    assert "could not be started" in failure.details


def test_tool_missing_names_the_tool_and_the_install_command():
    failure = tool_missing(Binary.YTDLP)
    assert "yt-dlp" in failure.message
    assert "brew install yt-dlp" in failure.message


@pytest.mark.parametrize("kind", list(FailureKind))
def test_every_kind_has_a_message(kind):
    failure = make_failure(kind, details="raw")
    assert failure.message.strip()
    assert failure.details == "raw"
    assert failure.stops_batch is (
        kind in {FailureKind.TOOL_MISSING, FailureKind.DISK_FULL, FailureKind.NOT_WRITABLE}
    )


def test_unrecognised_ytdlp_failure_suggests_upgrading():
    assert "brew upgrade yt-dlp" in make_failure(FailureKind.UNRECOGNISED_YTDLP).message


def test_disk_full_message_does_not_blame_the_output_folder():
    assert "folder" not in make_failure(FailureKind.DISK_FULL).message.lower()


@pytest.mark.parametrize(
    ("error_number", "kind"),
    [
        (errno.ENOSPC, FailureKind.DISK_FULL),
        (errno.EACCES, FailureKind.NOT_WRITABLE),
        (errno.EROFS, FailureKind.NOT_WRITABLE),
        (errno.ENAMETOOLONG, FailureKind.UNRECOGNISED),
    ],
)
def test_from_oserror(error_number, kind):
    failure = from_oserror(OSError(error_number, "the reason", "/some/path"))
    assert failure.kind is kind
    assert failure.message
    assert "the reason" in failure.details
    assert "/some/path" in failure.details


# -- yt-dlp ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("fixture", "kind"),
    [
        ("error_unsupported_url.txt", FailureKind.NO_VIDEO_FOUND),
        ("error_not_a_url.txt", FailureKind.NO_VIDEO_FOUND),
        ("error_http_404.txt", FailureKind.NO_VIDEO_FOUND),
        ("error_video_unavailable.txt", FailureKind.VIDEO_UNAVAILABLE),
        ("error_dns.txt", FailureKind.NETWORK),
    ],
)
def test_classify_ytdlp_from_captured_output(fixture_text, fixture, kind):
    stderr = fixture_text(f"ytdlp/{fixture}")
    failure = classify_ytdlp(failed(stderr), "yt-dlp 2026.08.19")
    assert failure.kind is kind
    assert failure.stops_batch is False
    assert failure.message
    assert stderr.strip() in failure.details  # warnings included, for diagnosis
    assert "yt-dlp 2026.08.19" in failure.details


@pytest.mark.parametrize(
    ("error", "kind"),
    [
        ("ERROR: [youtube] abc: Private video. Sign in if you've been granted access", FailureKind.VIDEO_UNAVAILABLE),
        ("ERROR: [youtube] abc: Sign in to confirm your age", FailureKind.VIDEO_UNAVAILABLE),
        ("ERROR: [youtube] abc: Video unavailable. This video has been removed by the uploader", FailureKind.VIDEO_UNAVAILABLE),
        ("ERROR: [x] abc: The uploader has not made this video available in your country", FailureKind.VIDEO_UNAVAILABLE),
        ("ERROR: [x] abc: Join this channel to get access to members-only content", FailureKind.VIDEO_UNAVAILABLE),
        ("ERROR: unable to download video data: The read operation timed out", FailureKind.NETWORK),
        ("ERROR: [x] abc: Unable to download webpage: [Errno 54] Connection reset by peer", FailureKind.NETWORK),
        ("ERROR: unable to write data: [Errno 28] No space left on device", FailureKind.DISK_FULL),
        ("ERROR: unable to open for writing: [Errno 13] Permission denied: '/x/source.webm.part'", FailureKind.NOT_WRITABLE),
        ("ERROR: [youtube] abc: Unable to extract something; please report this issue", FailureKind.UNRECOGNISED_YTDLP),
    ],
)  # fmt: skip
def test_classify_ytdlp_other_rules(error, kind):
    # These lines are written from yt-dlp's known wording, not captured from a run:
    # reproducing them needs private, region-blocked or members-only videos.
    assert classify_ytdlp(failed(error)).kind is kind


def test_ytdlp_warnings_never_decide_the_outcome():
    stderr = (
        "WARNING: [youtube] abc: Video unavailable in some formats, timed out, Permission denied\n"
        "WARNING: Your yt-dlp version (2026.08.19) is older than 90 days!\n"
        "ERROR: [youtube] abc: Something this app has never seen\n"
    )
    failure = classify_ytdlp(failed(stderr))
    assert failure.kind is FailureKind.UNRECOGNISED_YTDLP
    assert "brew upgrade yt-dlp" in failure.message
    assert "WARNING: Your yt-dlp version" in failure.details


def test_ytdlp_failure_without_any_output_is_unrecognised_not_blank():
    failure = classify_ytdlp(failed(""))
    assert failure.kind is FailureKind.UNRECOGNISED_YTDLP
    assert failure.message and failure.details


def test_ytdlp_that_did_not_start_is_tool_missing():
    failure = classify_ytdlp(ProcessResult(started=False, exit_code=-1, crashed=False))
    assert failure.kind is FailureKind.TOOL_MISSING
    assert "brew install yt-dlp" in failure.message
