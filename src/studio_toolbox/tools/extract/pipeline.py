"""The extraction job: yt-dlp looks up and downloads, ffmpeg converts. Qt-free."""

from __future__ import annotations

import shlex
import shutil
import tempfile
from collections.abc import Callable, Generator
from dataclasses import dataclass, replace
from pathlib import Path

from studio_toolbox.core import outputs
from studio_toolbox.core.binaries import Binary
from studio_toolbox.core.failures import (
    Failure,
    FailureKind,
    classify_ffmpeg,
    classify_ytdlp,
    from_oserror,
    make_failure,
)
from studio_toolbox.core.ffmpeg import (
    convert_args,
    ffmetadata_text,
    parse_progress_line,
    progress_fraction,
)
from studio_toolbox.core.formats import OutputFormat, Quality, QualityKind
from studio_toolbox.core.jobs import (
    ItemFinished,
    ItemInfo,
    ItemOutcome,
    ItemStarted,
    ItemStatus,
    JobEvent,
    Pipeline,
    ProcessResult,
    ProcessSpec,
    Progress,
    Stage,
    StageChanged,
)
from studio_toolbox.core.outputs import ConflictPolicy
from studio_toolbox.core.ytdlp import (
    DOWNLOAD_NAME,
    YtdlpOutputError,
    download_args,
    lookup_args,
    parse_download_line,
    parse_lookup,
)

ITEM = 0  # v1 extracts one video per job; events still carry an item index
_LOSSLESS_BIT_DEPTH = 16  # online audio is lossy: more bits would only be padding


@dataclass(frozen=True)
class ExtractRequest:
    url: str
    format: OutputFormat
    quality: Quality  # only the bitrate is used
    output_folder: Path
    # What a Qt-free pipeline cannot look up itself:
    ffmpeg_dir: Path  # given to yt-dlp, which may need ffmpeg for some downloads
    details_header: str = ""  # tool versions etc., put at the top of failure details
    deno_found: bool = True
    conflict_policy: ConflictPolicy = ConflictPolicy.KEEP_BOTH
    ytdlp_extra_args: tuple[str, ...] = ()  # tests add --enable-file-urls


@dataclass
class _Leftovers:
    """What must not outlive the job, whichever way it ends."""

    work_dir: Path | None = None
    partial: Path | None = None

    def remove(self) -> None:
        if self.work_dir is not None:
            shutil.rmtree(self.work_dir, ignore_errors=True)
        if self.partial is not None:
            outputs.discard(self.partial)


_Steps = Generator[ProcessSpec | JobEvent, ProcessResult | None, ItemOutcome]


def extract_audio(request: ExtractRequest) -> Pipeline:
    """Turn the video at `request.url` into one audio file in the output folder.

    Whatever happens, including cancellation, only the finished file remains:
    the work directory and any partial output are removed.
    """
    yield ItemStarted(ITEM)
    leftovers = _Leftovers()
    try:
        outcome = yield from _steps(request, leftovers)
    finally:
        leftovers.remove()
    yield ItemFinished(ITEM, outcome)


def _failed(failure: Failure) -> ItemOutcome:
    return ItemOutcome(ItemStatus.FAILED, failure=failure)


def _steps(request: ExtractRequest, leftovers: _Leftovers) -> _Steps:
    # -- work directory, and the URL in a file (it never travels as an argument)
    try:
        work = Path(tempfile.mkdtemp(prefix="studio-toolbox-"))
        leftovers.work_dir = work
        url_file = work / "url.txt"
        url_file.write_text(request.url + "\n", encoding="utf-8")
    except OSError as exc:
        return _failed(_in_temporary_storage(from_oserror(exc)))

    # -- lookup
    yield StageChanged(ITEM, Stage.LOOKUP)
    yield Progress(ITEM, None)
    args = lookup_args(url_file, request.ffmpeg_dir, request.ytdlp_extra_args)
    result = yield ProcessSpec(Binary.YTDLP, tuple(args), capture_stdout=True)
    if not result.ok:
        return _failed(_ytdlp_failure(request, result, args))
    try:
        info = parse_lookup(result.stdout)
    except YtdlpOutputError as exc:
        details = _details(request, "yt-dlp", args, f"{exc}\n\n{result.stderr_tail}")
        return _failed(_unrecognised_ytdlp(request, details))
    if info.is_playlist:
        details = _details(request, "yt-dlp", args, result.stderr_tail)
        return _failed(make_failure(FailureKind.PLAYLIST_NOT_SUPPORTED, details))
    yield ItemInfo(ITEM, info.title, info.duration_s)

    # -- download, from the lookup's own answer
    tags = {"title": info.title}
    if info.uploader:
        tags["artist"] = info.uploader
    try:
        info_file = work / "info.json"
        info_file.write_text(result.stdout, encoding="utf-8")
        tags_file = work / "tags.txt"
        tags_file.write_text(ffmetadata_text(tags), encoding="utf-8")
    except OSError as exc:
        return _failed(_in_temporary_storage(from_oserror(exc)))
    yield StageChanged(ITEM, Stage.DOWNLOAD)
    yield Progress(ITEM, None)
    args = download_args(info_file, work, request.ffmpeg_dir, request.ytdlp_extra_args)
    result = yield ProcessSpec(Binary.YTDLP, tuple(args), on_stdout_line=_download_progress)
    if not result.ok:
        return _failed(_ytdlp_failure(request, result, args))
    source = _downloaded_file(work)
    if source is None:
        details = _details(request, "yt-dlp", args, "yt-dlp reported success but saved no file.")
        return _failed(_unrecognised_ytdlp(request, details))

    # -- convert, to a hidden partial file in the output folder
    yield StageChanged(ITEM, Stage.CONVERT)
    yield Progress(ITEM, None if info.duration_s is None else 0.0)
    folder = request.output_folder
    stem = outputs.sanitize_filename(info.title)
    extension = request.format.extension
    partial = outputs.partial_path(folder, stem, extension)
    leftovers.partial = partial
    args = convert_args(
        source, partial, request.format, _quality(request), None, metadata_file=tags_file
    )
    result = yield ProcessSpec(
        Binary.FFMPEG, tuple(args), on_stdout_line=_convert_progress(info.duration_s)
    )
    if not result.ok:
        failure = classify_ffmpeg(result, _details(request, "ffmpeg", args))
        return _failed(_in_output_folder(failure, folder))
    try:
        output = outputs.finalize(partial, folder, stem, extension, request.conflict_policy)
    except OSError as exc:
        return _failed(_in_output_folder(from_oserror(exc), folder))
    return ItemOutcome(ItemStatus.DONE, output_path=output)


def _quality(request: ExtractRequest) -> Quality:
    if request.format.quality_kind is QualityKind.BITRATE:
        return Quality(bitrate_kbps=request.quality.bitrate_kbps)
    return Quality(bit_depth=_LOSSLESS_BIT_DEPTH)  # and the source's sample rate


def _download_progress(line: str) -> JobEvent | None:
    progress = parse_download_line(line)
    return Progress(ITEM, progress.fraction) if progress is not None else None


def _convert_progress(duration_s: float | None) -> Callable[[str], JobEvent | None]:
    def parse(line: str) -> JobEvent | None:
        position = parse_progress_line(line)
        if position is None:
            return None
        fraction = progress_fraction(position, duration_s)
        return Progress(ITEM, fraction) if fraction is not None else None

    return parse


def _downloaded_file(work: Path) -> Path | None:
    candidates = [
        path
        for path in sorted(work.glob(f"{DOWNLOAD_NAME}.*"))
        if path.is_file() and path.suffix not in (".part", ".ytdl")
    ]
    return candidates[0] if candidates else None


# -- failures --------------------------------------------------------------------


def _details(request: ExtractRequest, tool: str, args: list[str], extra: str = "") -> str:
    parts = [request.details_header.strip(), shlex.join([tool, *args]), extra.strip()]
    return "\n".join(part for part in parts if part)


def _ytdlp_failure(request: ExtractRequest, result: ProcessResult, args: list[str]) -> Failure:
    failure = classify_ytdlp(result, _details(request, "yt-dlp", args))
    if failure.kind is FailureKind.UNRECOGNISED_YTDLP:
        return _unrecognised_ytdlp(request, failure.details)
    # yt-dlp writes only into the work directory.
    return _in_temporary_storage(failure)


def _unrecognised_ytdlp(request: ExtractRequest, details: str) -> Failure:
    if not request.deno_found:
        # yt-dlp needs deno for YouTube; without it, "update yt-dlp" is the wrong advice.
        return make_failure(
            FailureKind.UNRECOGNISED_YTDLP,
            details,
            message=(
                "The download failed, and deno, which yt-dlp needs for some sites "
                "including YouTube, was not found. Install it with `brew install deno`, "
                "then try again."
            ),
        )
    return make_failure(FailureKind.UNRECOGNISED_YTDLP, details)


def _in_temporary_storage(failure: Failure) -> Failure:
    """Name the place that is actually affected: downloads go to the system's temporary storage."""
    if failure.kind is FailureKind.DISK_FULL:
        message = (
            "Your Mac's temporary storage (the system disk) is full, so the download "
            "could not be saved. Free up some space on the system disk and try again."
        )
    elif failure.kind is FailureKind.NOT_WRITABLE:
        message = (
            "Your Mac's temporary storage could not be written to, so the download "
            "could not be saved. See Details for the reason."
        )
    else:
        return failure
    return replace(failure, message=message)


def _in_output_folder(failure: Failure, folder: Path) -> Failure:
    if failure.kind is FailureKind.DISK_FULL:
        message = (
            f"The disk that holds the output folder “{folder}” is full. "
            "Free up some space or choose another folder, then try again."
        )
    elif failure.kind is FailureKind.NOT_WRITABLE:
        message = (
            f"The output folder “{folder}” cannot be written to. "
            "Choose another folder or change its permissions, then try again."
        )
    elif failure.kind is FailureKind.UNSUPPORTED_INPUT:
        message = "No audio that FFmpeg can convert was found in this video."
    else:
        return failure
    return replace(failure, message=message)
