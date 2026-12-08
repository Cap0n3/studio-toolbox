"""Turning tool failures into a message the user can act on.

Classification is data: an ordered list of (pattern, kind) per tool, applied to
the tool's error output; the first match wins. Each rule is backed by captured
output in tests/fixtures, so when a tool changes its wording the fix is one
rule and one fixture.
"""

from __future__ import annotations

import errno
import re
from dataclasses import dataclass
from enum import Enum, auto
from typing import TYPE_CHECKING

from studio_toolbox.core.binaries import Binary

if TYPE_CHECKING:  # jobs.py imports this module for ItemOutcome
    from studio_toolbox.core.jobs import ProcessResult


class FailureKind(Enum):
    TOOL_MISSING = auto()
    UNSUPPORTED_INPUT = auto()
    DISK_FULL = auto()
    NOT_WRITABLE = auto()
    NO_VIDEO_FOUND = auto()
    VIDEO_UNAVAILABLE = auto()
    NETWORK = auto()
    PLAYLIST_NOT_SUPPORTED = auto()
    UNRECOGNISED_YTDLP = auto()
    UNRECOGNISED = auto()
    INTERNAL = auto()


@dataclass(frozen=True)
class Failure:
    kind: FailureKind
    message: str  # plain language, says what to do next
    details: str  # raw text for the "Details" disclosure
    stops_batch: bool  # the remaining items would fail the same way


_STOPS_BATCH = frozenset(
    {FailureKind.TOOL_MISSING, FailureKind.DISK_FULL, FailureKind.NOT_WRITABLE}
)

_MESSAGES: dict[FailureKind, str] = {
    FailureKind.TOOL_MISSING: (
        "A required tool could not be started. Install it with Homebrew, then press Check again."
    ),
    FailureKind.UNSUPPORTED_INPUT: (
        "This file could not be read as audio. It may be missing, damaged, "
        "or in a format FFmpeg does not support."
    ),
    # Does not name a folder: during extraction the full disk may be the
    # temporary volume rather than the destination.
    FailureKind.DISK_FULL: "The disk is full. Free up some space and try again.",
    FailureKind.NOT_WRITABLE: (
        "The output folder cannot be written to. Choose another folder or "
        "change its permissions, then try again."
    ),
    FailureKind.NO_VIDEO_FOUND: "No video was found at this address. Check the URL and try again.",
    FailureKind.VIDEO_UNAVAILABLE: (
        "This video is not publicly available (private, removed, region-blocked "
        "or behind a login). Studio Toolbox cannot sign in to sites."
    ),
    FailureKind.NETWORK: "The connection failed. Check your network and try again.",
    FailureKind.PLAYLIST_NOT_SUPPORTED: (
        "Playlists are not supported. Paste the address of a single video."
    ),
    FailureKind.UNRECOGNISED_YTDLP: (
        "The download failed. Sites change often and yt-dlp may be out of date: "
        "run `brew upgrade yt-dlp` in a terminal, then try again."
    ),
    FailureKind.UNRECOGNISED: "FFmpeg could not finish this file. See Details for its output.",
    FailureKind.INTERNAL: (
        "Studio Toolbox ran into an unexpected problem and stopped this job. "
        "You can start it again; Details has the technical report."
    ),
}


def make_failure(kind: FailureKind, details: str = "", message: str | None = None) -> Failure:
    """Build a Failure with the standard message and batch rule for `kind`."""
    return Failure(
        kind=kind,
        message=message or _MESSAGES[kind],
        details=details,
        stops_batch=kind in _STOPS_BATCH,
    )


def tool_missing(binary: Binary, details: str = "") -> Failure:
    return make_failure(
        FailureKind.TOOL_MISSING,
        details,
        message=(
            f"{binary.executable} could not be started. Install it with "
            f"`{binary.install_command}`, then press Check again."
        ),
    )


Rule = tuple[re.Pattern[str], FailureKind]


def _rules(*pairs: tuple[str, FailureKind]) -> tuple[Rule, ...]:
    return tuple((re.compile(pattern, re.IGNORECASE), kind) for pattern, kind in pairs)


# Order matters. Any failure to open the *input* is about that one file, even
# when the reason is "Permission denied", so it is matched before the
# permission rules, which are about the output folder and stop the batch.
FFMPEG_RULES: tuple[Rule, ...] = _rules(
    (r"No space left on device|Errno 28", FailureKind.DISK_FULL),
    (r"Error opening input", FailureKind.UNSUPPORTED_INPUT),
    (r"Permission denied|Read-only file system|Errno 13|Errno 30", FailureKind.NOT_WRITABLE),
    (
        r"Invalid data found when processing input"
        r"|does not contain any stream"
        r"|matches no streams",
        FailureKind.UNSUPPORTED_INPUT,
    ),
)


# Applied only to yt-dlp's "ERROR:" lines; its warnings (out of date, no
# JavaScript runtime) stay in the details and must never decide the outcome.
# Captured from yt-dlp 2026.08.19; see tests/fixtures/ytdlp.
YTDLP_RULES: tuple[Rule, ...] = _rules(
    (r"No space left on device|Errno 28", FailureKind.DISK_FULL),
    (r"Permission denied|Read-only file system|Errno 13|Errno 30", FailureKind.NOT_WRITABLE),
    (
        r"Failed to resolve|nodename nor servname|Temporary failure in name resolution"
        r"|timed out|Connection reset|Connection refused|Network is unreachable"
        r"|No route to host|Connection aborted",
        FailureKind.NETWORK,
    ),
    (
        r"Private video|video (is )?unavailable|Sign in to confirm"
        r"|available in your country|geo.?restricted|members-only|has been removed|This video is private"
        r"|age.restricted",
        FailureKind.VIDEO_UNAVAILABLE,
    ),
    (r"Unsupported URL|is not a valid URL|HTTP Error 404", FailureKind.NO_VIDEO_FOUND),
)


def _describe(result: ProcessResult, context: str) -> str:
    if not result.started:
        status = "The process could not be started."
    elif result.crashed:
        status = f"The process ended abnormally (exit code {result.exit_code})."
    else:
        status = f"Exit code {result.exit_code}."
    parts = [context.strip(), status, result.stderr_tail.strip()]
    return "\n\n".join(part for part in parts if part)


def _match(rules: tuple[Rule, ...], text: str) -> FailureKind | None:
    return next((kind for pattern, kind in rules if pattern.search(text)), None)


def classify_ffmpeg(result: ProcessResult, context: str = "") -> Failure:
    """Classify a failed ffmpeg run.

    `context` is free text placed at the top of the details, typically the
    command line and the tool version.
    """
    details = _describe(result, context)
    if not result.started:
        return tool_missing(Binary.FFMPEG, details)
    kind = _match(FFMPEG_RULES, result.stderr_tail) or FailureKind.UNRECOGNISED
    return make_failure(kind, details)


def classify_ytdlp(result: ProcessResult, context: str = "") -> Failure:
    """Classify a failed yt-dlp run. Anything unrecognised suggests updating yt-dlp."""
    details = _describe(result, context)
    if not result.started:
        return tool_missing(Binary.YTDLP, details)
    errors = "\n".join(
        line for line in result.stderr_tail.splitlines() if line.startswith("ERROR:")
    )
    kind = _match(YTDLP_RULES, errors) or FailureKind.UNRECOGNISED_YTDLP
    return make_failure(kind, details)


def from_oserror(exc: OSError) -> Failure:
    """Classify an error from the app's own file operations."""
    details = f"{type(exc).__name__}: {exc}"
    if exc.errno in (errno.ENOSPC, errno.EDQUOT):
        return make_failure(FailureKind.DISK_FULL, details)
    if exc.errno in (errno.EACCES, errno.EPERM, errno.EROFS):
        return make_failure(FailureKind.NOT_WRITABLE, details)
    return make_failure(
        FailureKind.UNRECOGNISED,
        details,
        message="The output file could not be saved. See Details for the reason.",
    )
