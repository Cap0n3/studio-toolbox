"""The conversion job: one ffmpeg run per file, in list order. Qt-free."""

from __future__ import annotations

import shlex
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from studio_toolbox.core import outputs
from studio_toolbox.core.binaries import Binary
from studio_toolbox.core.failures import Failure, classify_ffmpeg, from_oserror
from studio_toolbox.core.ffmpeg import convert_args, parse_progress_line, progress_fraction
from studio_toolbox.core.formats import OutputFormat, Quality
from studio_toolbox.core.jobs import (
    ItemFinished,
    ItemOutcome,
    ItemStarted,
    ItemStatus,
    JobEvent,
    Pipeline,
    ProcessSpec,
    Progress,
)
from studio_toolbox.core.media import MediaInfo
from studio_toolbox.core.outputs import ConflictPolicy


@dataclass(frozen=True)
class ConvertItem:
    source: Path  # absolute
    media: MediaInfo | None  # from the probe made when the file was added


@dataclass(frozen=True)
class ConvertRequest:
    items: tuple[ConvertItem, ...]
    format: OutputFormat
    quality: Quality
    output_folder: Path | None  # None: the same folder as each source file
    conflict_policy: ConflictPolicy = ConflictPolicy.KEEP_BOTH
    ffmpeg_version: str | None = None  # shown in failure details only


def destination_folder(item: ConvertItem, output_folder: Path | None) -> Path:
    return output_folder if output_folder is not None else item.source.parent


def _progress_parser(index: int, duration_s: float | None) -> Callable[[str], JobEvent | None]:
    def parse(line: str) -> JobEvent | None:
        position = parse_progress_line(line)
        if position is None:
            return None
        fraction = progress_fraction(position, duration_s)
        # Without a duration the item stays indeterminate; nothing new to report.
        return Progress(index, fraction) if fraction is not None else None

    return parse


def _failure_context(request: ConvertRequest, args: list[str]) -> str:
    command = shlex.join(["ffmpeg", *args])
    return f"{request.ffmpeg_version}\n{command}" if request.ffmpeg_version else command


def convert_batch(request: ConvertRequest) -> Pipeline:
    """Convert every item of the request, one after another.

    A failed file does not stop the batch unless the failure would repeat for
    every remaining file (disk full, folder not writable, ffmpeg missing).
    Whatever happens, including cancellation, no partial file is left behind.
    """
    extension = request.format.extension
    for index, item in enumerate(request.items):
        yield ItemStarted(index)
        folder = destination_folder(item, request.output_folder)
        stem = item.source.stem
        duration = item.media.duration_s if item.media is not None else None
        yield Progress(index, None if duration is None else 0.0)

        failure: Failure | None = None
        output: Path | None = None
        partial = outputs.partial_path(folder, stem, extension)
        try:
            args = convert_args(item.source, partial, request.format, request.quality, item.media)
            result = yield ProcessSpec(
                Binary.FFMPEG, tuple(args), on_stdout_line=_progress_parser(index, duration)
            )
            if result.ok:
                try:
                    output = outputs.finalize(
                        partial, folder, stem, extension, request.conflict_policy
                    )
                except OSError as exc:
                    failure = from_oserror(exc)
            else:
                failure = classify_ffmpeg(result, _failure_context(request, args))
        finally:
            # After a successful finalize the partial is already gone.
            outputs.discard(partial)

        if failure is None:
            yield ItemFinished(index, ItemOutcome(ItemStatus.DONE, output_path=output))
        else:
            yield ItemFinished(index, ItemOutcome(ItemStatus.FAILED, failure=failure))
            if failure.stops_batch:
                return
