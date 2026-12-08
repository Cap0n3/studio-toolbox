"""Where output files go and how they get their final name.

Tools write to a hidden, uniquely named partial file in the destination
folder. `finalize` then claims a free final name without ever replacing an
existing file; `discard` removes the partial after a failure or cancel.
"""

from __future__ import annotations

import errno
import logging
import os
import re
import secrets
from enum import Enum, auto
from itertools import count
from pathlib import Path

from studio_toolbox.core.failures import Failure, FailureKind, make_failure

log = logging.getLogger(__name__)

_MAX_NAME_BYTES = 255  # APFS and HFS+ limit for one path component
_MAX_STEM_BYTES = 200  # leaves room for " (n)", the extension and partial-file decoration
_FALLBACK_STEM = "audio"

# Errors from link() that mean "this file system has no hard links", as
# opposed to a real failure such as a missing permission on the folder.
_LINK_UNSUPPORTED = frozenset(
    {errno.ENOTSUP, errno.EOPNOTSUPP, errno.EPERM, errno.ENOSYS, errno.EMLINK}
)


class ConflictPolicy(Enum):
    KEEP_BOTH = auto()  # add " (1)", " (2)", ... to the new file's name


def _truncate_utf8(text: str, max_bytes: int) -> str:
    return text.encode("utf-8")[:max_bytes].decode("utf-8", errors="ignore")


def check_destination(folder: Path) -> Failure | None:
    """Return why `folder` cannot receive output files, or None when it can."""
    if not folder.exists():
        reason = f"The folder “{folder}” does not exist. Choose another folder."
    elif not folder.is_dir():
        reason = f"“{folder}” is not a folder. Choose a folder for the output."
    elif not os.access(folder, os.W_OK | os.X_OK):
        reason = (
            f"The folder “{folder}” cannot be written to. Choose another folder "
            "or change its permissions."
        )
    else:
        return None
    return make_failure(FailureKind.NOT_WRITABLE, details=str(folder), message=reason)


def partial_path(folder: Path, stem: str, ext: str) -> Path:
    """Return a hidden, unique path in `folder` for a file still being written.

    The real extension stays at the end so ffmpeg picks the right muxer. The
    file is not created.
    """
    suffix = f".{secrets.token_hex(4)}.partial.{ext}"
    stem_budget = _MAX_NAME_BYTES - 1 - len(suffix.encode("utf-8"))
    return folder / f".{_truncate_utf8(stem, stem_budget)}{suffix}"


def _candidates(folder: Path, stem: str, ext: str):
    for n in count():
        yield folder / (f"{stem}.{ext}" if n == 0 else f"{stem} ({n}).{ext}")


def finalize(partial: Path, folder: Path, stem: str, ext: str, policy: ConflictPolicy) -> Path:
    """Give the finished `partial` its final name in `folder` and return it.

    An existing file is never replaced: the first free name among `stem.ext`,
    `stem (1).ext`, ... is claimed. link() fails if the name exists, so there
    is no gap between checking and claiming. Raises OSError if the file cannot
    be claimed; the partial is then left for the caller to discard.
    """
    if policy is not ConflictPolicy.KEEP_BOTH:
        raise ValueError(f"Unsupported conflict policy: {policy}")
    for candidate in _candidates(folder, stem, ext):
        try:
            os.link(partial, candidate)
        except FileExistsError:
            continue
        except OSError as exc:
            if exc.errno not in _LINK_UNSUPPORTED:
                raise
            return _finalize_by_rename(partial, folder, stem, ext)
        os.unlink(partial)
        return candidate
    raise AssertionError("unreachable")


def _finalize_by_rename(partial: Path, folder: Path, stem: str, ext: str) -> Path:
    # For file systems without hard links (exFAT, some network shares). The
    # check and the rename are separate steps; that small window is accepted.
    for candidate in _candidates(folder, stem, ext):
        if not os.path.lexists(candidate):
            os.rename(partial, candidate)
            return candidate
    raise AssertionError("unreachable")


def discard(path: Path) -> None:
    """Remove a partial file. A missing file is fine.

    Runs during cleanup, where raising would mask the outcome being reported,
    so a file that cannot be removed is logged instead.
    """
    try:
        path.unlink(missing_ok=True)
    except OSError:
        log.warning("Could not remove partial file %s", path, exc_info=True)


_UNSAFE_CHARACTERS = re.compile(r"[/:\x00-\x1f\x7f]")
_WHITESPACE = re.compile(r"\s+")


def sanitize_filename(title: str) -> str:
    """Turn free text (a video title) into a safe file name stem.

    "/" separates path components and ":" is shown as "/" by Finder, so both
    become "-"; control characters go the same way. Leading dots are removed so
    the file is not hidden. Never returns an empty string.
    """
    name = _WHITESPACE.sub(" ", title)  # first, so tabs and newlines become spaces
    name = _UNSAFE_CHARACTERS.sub("-", name).strip().lstrip(".").strip()
    name = _truncate_utf8(name, _MAX_STEM_BYTES).strip()
    return name or _FALLBACK_STEM
