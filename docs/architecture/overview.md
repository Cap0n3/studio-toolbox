# Studio Toolbox: Architecture Overview

Status: `core/` and `runtime/` are implemented and tested (implementation steps 1 to 8); the shell and
the conversion tool are being built; extraction is designed but not built. Sections that describe
unbuilt parts say so. Stack is fixed by `CLAUDE.md` and not discussed here.
Decision records are in `decisions/`; this file describes the structure they add up to.

Facts checked on the development machine (2026-12-08, Apple Silicon):
ffmpeg and ffprobe 9.1 and yt-dlp 2026.08.19 are in `/opt/homebrew/bin`; Homebrew installs deno as a
yt-dlp dependency; Homebrew Python is 3.14. The project runs on PySide6-Essentials 6.12.1 through uv.

## 1. Shape in one paragraph

One Python package, one process, no threads. Three layers plus the tools:
`core` (pure Python: command building, output parsing, error classification, file naming),
`runtime` (QtCore only: runs processes, drives jobs, probes files, locates binaries, wraps QSettings),
`app` (the window shell and shared widgets), and `tools/<name>` (one package per tool: a Qt-free
pipeline and preferences, plus a view). A job is a Python generator that yields "run this process" and
"tell the UI this" and receives process results; a single `JobRunner` executes it on QProcess. All
asynchrony comes from QProcess signals on the GUI thread.

## 2. Layout

```
pyproject.toml                 uv project, src layout, requires-python >=3.13
                               deps: PySide6-Essentials; dev: pytest, pytest-qt
                               [project.scripts] studio-toolbox = "studio_toolbox.__main__:main"
src/studio_toolbox/
  __main__.py                  main(): QApplication, app identity, signal handling, MainWindow
  core/                        NO Qt imports
    binaries.py                Binary enum, locate(), child_environment()
    formats.py                 OutputFormat table, Quality, resolve "same as source"
    media.py                   MediaInfo, parse_ffprobe_json()
    ffmpeg.py                  probe_args(), convert_args(), parse_progress_line(), progress_fraction()
                               (to add for extraction: ffmetadata_text())
    ytdlp.py                   (not built) lookup_args(), download_args(), parse_lookup(),
                               parse_download_line(), age_days()
    failures.py                FailureKind, Failure, classify_ffmpeg(), classify_ytdlp(), from_oserror()
    outputs.py                 partial_path(), finalize(), discard(), sanitize_filename(),
                               check_destination(), ConflictPolicy
    jobs.py                    ProcessSpec, ProcessResult, job events, ItemOutcome, JobOutcome, Pipeline
  runtime/                     QtCore only, no widgets
    process.py                 ProcessRunner: one QProcess, line splitting, group kill
    job_runner.py              JobRunner, JobHandle: drives one Pipeline at a time
    probe_queue.py             ProbeQueue: bounded-parallel ffprobe
    binary_service.py          BinaryService: locate + version, re-checkable
    settings.py                SettingsStore: a QSettings group
  app/
    context.py                 AppContext
    tool.py                    ToolDefinition
    main_window.py             sidebar + stacked pages, quit handling
    widgets/                   MissingToolsBanner, FailureView (message + Details),
                               FormatQualityPicker, FolderField
  tools/
    registry.py                TOOLS = (convert.tool.TOOL, extract.tool.TOOL)
    convert/
      pipeline.py              ConvertRequest, convert_batch()      (Qt-free)
      prefs.py                 ConvertPrefs <-> plain mapping       (Qt-free)
      view.py                  ConvertView(QWidget)
      tool.py                  TOOL = ToolDefinition(...)
    extract/
      pipeline.py              ExtractRequest, extract_audio()      (Qt-free)
      prefs.py                 ExtractPrefs <-> plain mapping       (Qt-free)
      view.py                  ExtractView(QWidget)
      tool.py                  TOOL = ToolDefinition(...)
tests/
  unit/                        plain pytest; PySide6 never imported
  qt/                          pytest-qt, offscreen; fake child processes
  integration/                 real ffmpeg/ffprobe/yt-dlp, offline
  fakes/fake_tool.py           scriptable stand-in for a CLI tool
  fixtures/                    captured tool output (progress, ffprobe JSON, error text)
```

Import rule (dependencies point one way):

```
core  <-  runtime  <-  app  <-  tools/*/view.py, tools/*/tool.py  <-  tools/registry.py  <-  __main__
core  <-  tools/*/pipeline.py, tools/*/prefs.py
```

- `core` and every `pipeline.py` / `prefs.py` import no Qt. A unit test enforces it: import those
  modules in a subprocess and assert `"PySide6" not in sys.modules`.
- Tools do not import each other. What two tools share goes down into `core` (logic) or `app/widgets` (UI).
- Tool packages keep `__init__.py` empty so importing `tools.convert.pipeline` does not pull in Qt.

## 3. How a tool plugs in  (ADR 0001)

```python
# app/tool.py
@dataclass(frozen=True)
class ToolDefinition:
    id: str                                  # stable; also the QSettings group name
    title: str                               # sidebar label
    icon: str | None
    required_binaries: frozenset[Binary]
    create_view: Callable[[AppContext], QWidget]

# app/context.py
@dataclass(frozen=True)
class AppContext:
    binaries: BinaryService
    jobs: JobRunner                          # the single app-wide runner
    def settings_for(self, tool_id: str) -> SettingsStore: ...
```

`MainWindow` iterates `tools.registry.TOOLS`. For each it adds a sidebar row (`QListWidget`) and a page
in a `QStackedWidget`. The page is a shell-owned wrapper: a `MissingToolsBanner` bound to
`required_binaries` (names the missing tool, shows `brew install <formula>`, has "Check again") above
the tool's own view. So tool detection UI (C6.1, E6.1, E6.2) is written once and every tool gets it.

A tool's view is a plain `QWidget`. There is no view base class and no lifecycle protocol. A view:
reads and writes its preferences through `context.settings_for(id)`; enables Start from
`context.binaries.missing(required)` and `context.jobs.is_busy` (both have change signals); builds a
request, calls its pipeline function, and hands the generator to `context.jobs.start()`.

Adding a third tool: a new package under `tools/`, one entry in `registry.py`. No shell changes.
Not built: dynamic discovery, entry points, plugin loading, per-tool menus. A tuple is enough.

## 4. Jobs  (ADR 0002)

### Types (`core/jobs.py`, Qt-free)

```python
@dataclass(frozen=True)
class ProcessSpec:
    binary: Binary
    args: tuple[str, ...]
    on_stdout_line: Callable[[str], JobEvent | None] | None = None   # pure parser
    capture_stdout: bool = False             # keep whole stdout (yt-dlp lookup JSON)

@dataclass(frozen=True)
class ProcessResult:
    started: bool                            # False: binary missing / not executable
    exit_code: int
    crashed: bool
    stdout: str                              # only when capture_stdout
    stderr_tail: str                         # last ~64 KB, shown under "Details"
    @property
    def ok(self) -> bool: ...

# Events; every one carries an item index so one-item and many-item jobs look the same.
@dataclass(frozen=True)
class ItemStarted:   item: int
@dataclass(frozen=True)
class ItemInfo:      item: int; title: str; duration_s: float | None
@dataclass(frozen=True)
class StageChanged:  item: int; stage: Stage      # LOOKUP, DOWNLOAD, CONVERT
@dataclass(frozen=True)
class Progress:      item: int; fraction: float | None   # None = indeterminate
@dataclass(frozen=True)
class ItemFinished:  item: int; outcome: ItemOutcome
JobEvent = ItemStarted | ItemInfo | StageChanged | Progress | ItemFinished

@dataclass(frozen=True)
class ItemOutcome:
    status: ItemStatus                       # DONE, FAILED
    output_path: Path | None = None
    failure: Failure | None = None

@dataclass(frozen=True)
class JobOutcome:
    items: Mapping[int, ItemOutcome]         # items that reached an end
    cancelled: bool                          # items absent from `items` were cancelled / not started
    failure: Failure | None                  # job-level failure that belongs to no item (INTERNAL only)

Pipeline = Generator[ProcessSpec | JobEvent, ProcessResult | None, None]
```

### The runner (`runtime/job_runner.py`)

```python
class JobHandle(QObject):
    event = Signal(object)                   # JobEvent
    finished = Signal(object)                # JobOutcome, emitted exactly once

class JobRunner(QObject):
    busy_changed = Signal(bool)
    is_busy: bool
    def start(self, pipeline: Pipeline) -> JobHandle   # error if busy
    def cancel(self) -> None                 # asynchronous; finished follows within ~2 s
    def shutdown(self) -> None               # synchronous; used on quit
```

Loop: `next/send` on the generator. A yielded `JobEvent` is emitted and the loop continues. A yielded
`ProcessSpec` is started through `ProcessRunner`, and the runner returns to the Qt event loop; stdout
lines go through `spec.on_stdout_line` and any event it returns is emitted; when the process ends the
`ProcessResult` is sent into the generator. `StopIteration` ends the job. The runner records
`ItemFinished` events to build the `JobOutcome`.

A job ends in exactly one of three ways, and a view must handle all three: completed
(`cancelled=False, failure=None`; look at the items), cancelled (`cancelled=True`), or broken
(`failure` set, kind `INTERNAL`, `cancelled=False`; items without an outcome were not completed).
The first step of a job runs from the event loop after `start()` returns, so connecting to the handle
right after `start()` misses nothing.

One runner for the app enforces "one job at a time" (scope assumption). If that assumption is dropped,
each tool gets its own runner; nothing else changes.

A pipeline never touches Qt and never blocks on the user. Anything that needs a question (for example a
future "Replace / Keep both / Skip" prompt) is asked by the view before the job starts and passed in
the request.

### Processes, cancellation, quit  (ADR 0003)

`ProcessRunner` starts every child with:

- absolute program path from `BinaryService`, arguments as a list (no shell, ever);
- environment from `core.binaries.child_environment()` (section 6);
- stdin from the null device; stdout and stderr on separate channels;
- `process.setUnixProcessParameters(QProcess.UnixProcessFlag.CreateNewSession)` (confirmed on PySide6
  6.12.1), so the child is the leader of its own process group and everything it spawns (yt-dlp starts
  ffmpeg and deno) stays in that group.

Output is split on `\n` and `\r`, decoded as UTF-8 with replacement.

Arguments are not passed through unchanged: on macOS QProcess converts them to decomposed Unicode
(NFD). Paths are unaffected in practice; text that ends up inside a file or is sent to a server is
affected. Such text is handed to tools in files, never as arguments (ADR 0008).

Cancel: `SIGTERM` to the group (`os.killpg(pid, SIGTERM)`); a 1.5 s `QTimer`; then `SIGKILL` to the
group. Independently of cancel, the group is sent `SIGKILL` whenever the direct child exits, for any
reason (success, failure, cancel): nothing a tool started may outlive it. When QProcess reports the
process finished, the runner calls `generator.close()`, which runs the pipeline's `finally` blocks
(file cleanup), then emits `finished(JobOutcome(cancelled=True))`.

Quit: `MainWindow.closeEvent` with a busy runner asks for confirmation, ignores the event, calls
`cancel()`, and closes when `finished` arrives. `QApplication.aboutToQuit` must call
`JobRunner.shutdown()`, `ProbeQueue.shutdown()` and `BinaryService.shutdown()` (version checks are
child processes too) as a backstop: `SIGKILL` the group, `waitForFinished(2000)`, close the
pipeline. `__main__` routes `SIGINT` and `SIGTERM` to `app.quit()` (with the usual short no-op QTimer so
Python gets to run the handler): because children are in their own session, Ctrl-C in the terminal no
longer reaches them directly, so the app must take them down.

Not covered: the app itself being killed with `SIGKILL`, or a crash of the interpreter. Children may
then keep running and partial files stay. Accepted for a personal tool.

A pipeline that raises is a bug, not a user error: the runner catches it, closes the generator, and
finishes the job with a `Failure(kind=INTERNAL)` carrying the traceback as details. The app stays usable.

### Flow: button press to outcome (conversion)

1. `ConvertView` Start: `binaries.refresh_paths()` (stat calls, instant); if something is missing the
   banner shows and nothing starts. `outputs.check_destination()` for each distinct target folder (C3.3).
2. View builds `ConvertRequest(items, format, quality, location, conflict_policy)` and calls
   `handle = jobs.start(convert_batch(request))`; locks its controls on `busy_changed`.
3. Per item the pipeline yields `ItemStarted(i)`, computes
   `partial = outputs.partial_path(dest_dir, stem, ext)` (a hidden, uniquely named file in the
   destination folder) and yields `ProcessSpec(FFMPEG, ffmpeg.convert_args(...), on_stdout_line=...)`.
4. ffmpeg writes `key=value` progress to stdout; the parser turns `out_time_us` and the probed
   duration into `Progress(i, fraction)`; the view updates the row.
5. On result: success -> `outputs.finalize(partial, dest_dir, stem, ext, policy)` gives the final path
   without overwriting; yield `ItemFinished(i, DONE)`. `finalize` can raise `OSError`: the pipeline
   catches it and reports `failures.from_oserror(exc)` for the item (uncaught, it would end the whole
   job as `INTERNAL`). Failure -> `failures.classify_ffmpeg(result)`;
   yield `ItemFinished(i, FAILED)`; if `failure.stops_batch` (disk full, not writable) return.
   A `finally` around the step calls `outputs.discard(partial)`.
6. Cancel at any point: group killed, generator closed, `finally` removes the partial, outcome is
   `cancelled=True`; the view marks rows with no outcome as cancelled.
7. `finished(outcome)`: the view shows the summary and unlocks.

## 5. Extraction pipeline  (ADR 0004, ADR 0008)  [not built yet]

yt-dlp looks up and downloads; the app runs ffmpeg itself, with the same `convert_args` as the
conversion tool. Three steps, one generator, one outcome. The pipeline first creates `<work>`, a
`tempfile.mkdtemp()` directory in the system temp area, and writes into it the files the tools read.

| Stage | Process | Notes |
|---|---|---|
| LOOKUP | `yt-dlp --dump-single-json --flat-playlist --no-playlist -a <work>/url.txt` | The URL is in `url.txt` (one line, UTF-8), not on the command line. stdout captured. `_type == "playlist"` -> `Failure(PLAYLIST_NOT_SUPPORTED)`. Otherwise yield `ItemInfo(title, duration)`. |
| DOWNLOAD | `yt-dlp --load-info-json <work>/info.json -f bestaudio/best -P <work> -o "source.%(ext)s" --newline --progress --progress-delta 0.25 --progress-template "download:STB %(progress.{status,downloaded_bytes,total_bytes,total_bytes_estimate})j"` | `info.json` is the captured lookup stdout, written by the pipeline. Reusing it avoids a second site lookup. |
| CONVERT | `ffmpeg ... -i <work>/source.<ext> -f ffmetadata -i <work>/tags.txt ... -map_metadata 1 ... <dest>/.<partial>` | Same builder, progress parser and `finalize` as conversion. Title and uploader are in `tags.txt`; tags inside the downloaded file are not carried. Bit depth 16, source sample rate. |

Common yt-dlp flags on both calls: `--ignore-config --color never --ffmpeg-location <dir>`.
Warnings are **not** suppressed: they go to stderr and so into "Details" (yt-dlp warns there when it is
more than 90 days old and when no JavaScript runtime is found). Classification therefore looks only at
lines beginning with `ERROR:`. `download_args` and `lookup_args` take `extra_args` so tests can add
`--enable-file-urls`.

Text reaches the tools through files because QProcess decomposes arguments (ADR 0008):

```python
# core/ffmpeg.py
def ffmetadata_text(tags: Mapping[str, str]) -> str
    # ";FFMETADATA1\n" then "key=value\n" per tag; in values, backslash-escape \ = ; # and newline
def convert_args(source, output, fmt, quality, media, metadata_file: Path | None = None) -> list[str]
    # metadata_file given: add "-f ffmetadata -i <file>" as input 1 and use "-map_metadata 1"
    # instead of "-map_metadata 0". The current `metadata: Mapping` parameter is removed.
```

The request carries what the Qt-free pipeline cannot look up itself: the ffmpeg directory, and a
details header built by the view from `BinaryService` (yt-dlp version, whether deno was found).

Cleanup is one `try/finally`: `shutil.rmtree(work)` and `outputs.discard(partial)`. Nothing but the
finished file is ever visible in the destination folder (E3.4).

Failure in any stage is classified and reported as the single item's `ItemOutcome`; the view never sees
which process failed except through the message and details.

Checked on this machine with yt-dlp 2026.08.19 against a local `file://` URL and an empty environment:
the lookup JSON is one line with `_type`, `title`, `duration`; `-a <file>` works with
`--dump-single-json`; `--load-info-json` downloads from the JSON; the progress template emits one JSON
object per line. `total_bytes` and `total_bytes_estimate` can both be absent: then
`Progress(fraction=None)`. With ffmpeg 9.1 through QProcess: a title with accents, Hangul and the
characters `= ; # \` passed in an ffmetadata file arrives intact and composed (NFC) in MP3, M4A, FLAC,
WAV and AIFF; the same title passed with `-metadata` arrives decomposed in all five.

ffmpeg progress, checked against the documentation and ffmpeg 9.1: `-progress pipe:1 -nostats
-loglevel error -stats_period 0.25` gives blocks of `key=value` lines on stdout ending with
`progress=continue` or `progress=end`; stderr then carries only real errors. Use `out_time_us`
(`out_time_ms` holds the same microsecond value despite its name; do not use it). Always pass `-nostdin`.

## 6. Locating binaries  (ADR 0005)

```python
# core/binaries.py
class Binary(Enum):                         # executable name, brew formula
    FFMPEG = ("ffmpeg", "ffmpeg"); FFPROBE = ("ffprobe", "ffmpeg"); YTDLP = ("yt-dlp", "yt-dlp")

SEARCH_DIRS = ("/opt/homebrew/bin", "/usr/local/bin")

def locate(binary, override: Path | None, search_dirs=SEARCH_DIRS, path_env: str | None = None) -> Path | None
    # order: override, search_dirs, then PATH as a last resort; must be an executable file
def child_environment(base: Mapping[str, str], search_dirs=SEARCH_DIRS) -> dict[str, str]
    # PATH = search_dirs + base PATH (deduplicated); PYTHONUTF8=1

# runtime/binary_service.py
class BinaryService(QObject):
    changed = Signal()
    def status(self, binary) -> BinaryStatus        # path | None, version | None
    def missing(self, required: Iterable[Binary]) -> list[Binary]
    def refresh_paths(self) -> None                 # synchronous stat calls; emits changed if different
    def refresh(self) -> None                       # refresh_paths + asynchronous "<tool> -version"
    def shutdown(self) -> None                      # kills running version checks; call on aboutToQuit
```

- Absence is a state, not an exception: `status().path is None`. `refresh()` runs at startup and on
  "Check again"; `refresh_paths()` on every Start.
- A process that fails to start gives `ProcessResult(started=False)`, classified as `TOOL_MISSING`, and
  the runner calls `refresh_paths()`; the banner appears on its own.
- The explicit child `PATH` matters as much as finding the three binaries: yt-dlp needs deno for
  YouTube and finds it through `PATH`, and a Finder-launched app gets only `/usr/bin:/bin:/usr/sbin:/sbin`.
- Version strings feed the "Details" text (E6.7 wants the yt-dlp version visible). The yt-dlp version
  is a date (`2026.08.19`), so its age is a pure calculation (`core/ytdlp.age_days`), enough for an
  "installed yt-dlp is old" notice (roadmap S8) with no extra process and no network.
- deno is not a `Binary` and never blocks Start. yt-dlp runs without it and reports
  `JS runtimes: none` only in verbose output; what YouTube then does is yt-dlp's business and changes
  between versions. The extraction view looks for `deno` in the same directories as the child `PATH`
  when it builds the details header, so an unrecognised failure shows "deno: not found" next to the
  yt-dlp version.
- An optional override is read from QSettings `binaries/<name>/path`. No UI for it in v1.

## 7. Probing added files

`ProbeQueue` (`runtime/probe_queue.py`) runs `ffprobe -v error -print_format json -show_format
-show_streams -select_streams a <file>` through `ProcessRunner`, at most 4 at a time, each with a 10 s
timeout. No threads.

```python
class ProbeQueue(QObject):
    progress = Signal(int, int)                         # done, total
    batch_finished = Signal(list)                       # list[ProbeResult], in input order
    def probe(self, paths: Sequence[Path]) -> None
    def shutdown(self) -> None

@dataclass(frozen=True)
class ProbeResult: path: Path; media: MediaInfo | None; reason: str | None

@dataclass(frozen=True)
class MediaInfo:                                        # core/media.py
    duration_s: float | None; format_name: str; codec: str
    sample_rate: int | None; channels: int | None; bit_depth: int | None; is_float: bool
```

The view expands a dropped folder one level, removes paths already listed, shows "Reading n of m",
and on `batch_finished` appends accepted files and shows one message listing the skipped ones (C1.5).
Adding files is disabled while a job runs (C1.4), so the queue and the runner never compete.

## 8. Formats and quality

`core/formats.py` holds one table; views build their controls from it and command builders read it.

```python
@dataclass(frozen=True)
class OutputFormat:
    id: str                 # "mp3", stable, stored in settings
    label: str              # "MP3"
    extension: str
    quality_kind: QualityKind            # BITRATE or PCM
    bitrates: tuple[int, ...] = ()
    default_bitrate: int | None = None

FORMATS: tuple[OutputFormat, ...]        # mp3, m4a, wav, flac, aiff
def codec_args(fmt, quality: Quality, source: MediaInfo | None) -> list[str]
```

Adding Opus is one table row and one branch in `codec_args`. A stored format id that is no longer in
the table falls back to the default, so changing the list never breaks saved settings.

"Same as source" bit depth must be resolved explicitly from `MediaInfo`; ffmpeg's defaults are wrong
for this. Verified on ffmpeg 9.1: a 24-bit FLAC converted to WAV with no codec option becomes
`pcm_s16le`. Proposed rule (see open questions): integer source keeps its depth up to 24; lossy, float
or unknown sources give 16-bit; extraction always uses 16-bit and the source sample rate.

Every conversion uses `-n -map 0:a:0 -vn -map_metadata 0`: first audio stream only, tags carried,
embedded cover art dropped. `-n` (never overwrite) is a safety net; the output is always a fresh
partial name, so it should never trigger. AIFF output also gets `-write_id3v2 1`: without it ffmpeg 9.1
writes only the title, and artist and album are lost.

Cover art (roadmap S7, not built): checked on ffmpeg 9.1, a JPEG or PNG cover is carried by adding
`-map 0:v:0? -c:v copy -disposition:v:0 attached_pic` in place of `-vn`, for MP3, M4A, FLAC and AIFF.
WAV cannot hold one (the muxer rejects the stream). The mapping must be added only when the probe
found a stream flagged `attached_pic` with codec `mjpeg` or `png`: mapping the picture stream of a
real video file makes the conversion fail. That means `probe_args` must stop selecting audio streams
only, and `MediaInfo` gains a "has usable cover" field.

## 9. Output files  (ADR 0006)

```python
# core/outputs.py
class ConflictPolicy(Enum): KEEP_BOTH = auto()          # v1 has one member
def check_destination(folder: Path) -> Failure | None   # exists, is a directory, writable
def partial_path(folder: Path, stem: str, ext: str) -> Path   # ".<stem>.<8 hex>.partial.<ext>"
def finalize(partial: Path, folder: Path, stem: str, ext: str, policy: ConflictPolicy) -> Path
def discard(path: Path) -> None                         # missing file is fine
def sanitize_filename(title: str) -> str
```

ffmpeg always writes to the partial path, never to a user-visible name and never over the source.
`finalize` claims `stem.ext`, `stem (1).ext`, ... with `os.link` (fails if the name exists, so there is
no check-then-write race), then removes the partial; on file systems without hard links it falls back
to exists-check plus `os.rename`. The final name is decided when the file is complete, so it is always
correct even if files appeared during the job.

## 10. Failures

```python
# core/failures.py
class FailureKind(Enum):
    TOOL_MISSING; UNSUPPORTED_INPUT; DISK_FULL; NOT_WRITABLE          # C6
    NO_VIDEO_FOUND; VIDEO_UNAVAILABLE; NETWORK; PLAYLIST_NOT_SUPPORTED # E6
    UNRECOGNISED_YTDLP                                                 # E6.7: suggest brew upgrade yt-dlp
    UNRECOGNISED                                                       # ffmpeg, generic
    INTERNAL

@dataclass(frozen=True)
class Failure:
    kind: FailureKind
    message: str            # plain-language, includes what to do next
    details: str            # command line, exit code, stderr tail, tool version
    stops_batch: bool       # DISK_FULL, NOT_WRITABLE, TOOL_MISSING

def classify_ffmpeg(result: ProcessResult, context: str) -> Failure
def classify_ytdlp(result: ProcessResult, context: str) -> Failure
def from_oserror(exc: OSError) -> Failure      # errno ENOSPC, EACCES, EROFS from our own file calls
```

Classification is an ordered list of `(regex, FailureKind)` per tool, applied to the stderr tail; first
match wins; no match gives `UNRECOGNISED_YTDLP` or `UNRECOGNISED`. It is never an empty message. The
rules are data, each backed by a captured-output fixture in `tests/fixtures/`, so when yt-dlp changes
its wording the fix is one rule and one fixture.

ffmpeg rules as built, in order. The order is deliberate: any failure to open the *input* concerns that
one file even when the reason is "Permission denied", so it is matched before the permission rules,
which are about the output folder and stop the batch.

| # | Kind | Evidence |
|---|---|---|
| 0 | TOOL_MISSING | `started == False` |
| 1 | DISK_FULL | `No space left on device`, `Errno 28` |
| 2 | UNSUPPORTED_INPUT | `Error opening input` |
| 3 | NOT_WRITABLE | `Permission denied`, `Read-only file system`, `Errno 13`, `Errno 30` |
| 4 | UNSUPPORTED_INPUT | `Invalid data found when processing input`, `does not contain any stream`, `matches no streams` |

yt-dlp rules, not built; a starting set to be confirmed against real output. They are applied only to
stderr lines beginning with `ERROR:` (warnings are kept for Details and must not match), with
`DISK_FULL` and `NOT_WRITABLE` first as above:

| Kind | Evidence |
|---|---|
| NO_VIDEO_FOUND | `Unsupported URL`, `is not a valid URL`, `HTTP Error 404` |
| VIDEO_UNAVAILABLE | `Private video`, `Video unavailable`, `Sign in to confirm`, `not available in your country`, `members-only`, `has been removed` |
| NETWORK | `Temporary failure in name resolution`, `nodename nor servname`, `timed out`, `Connection reset`, `Network is unreachable` |

`app/widgets/FailureView` renders any `Failure`: message, plus a collapsed "Details" with the raw text.

## 11. Settings  (ADR 0007)

`__main__` sets `organizationName`, `organizationDomain` and `applicationName` once, so the preferences
file is the same whether the app is started by command or later from a bundle.

```python
# runtime/settings.py
class SettingsStore:                         # wraps QSettings + a group prefix
    def __init__(self, group: str, settings: QSettings | None = None)
    def read(self) -> dict[str, str | int]   # all keys under the group
    def write(self, values: Mapping[str, str | int]) -> None
```

Each tool's `prefs.py` is a dataclass with `from_mapping()` (tolerant: unknown format ids, bad types and
missing folders fall back to defaults and report what was reset) and `to_mapping()`. Only strings and
integers are stored. What comes back is not typed: the INI backend (used in tests) returns every
integer as a string, the macOS plist backend returns it as an integer. `from_mapping()` must therefore
coerce (`int("192")`) and validate every value; `SettingsStore` does not.

```
app/geometry, app/last_tool
binaries/<name>/path                                   optional override
tools/convert/format
tools/convert/quality/<format_id>/bitrate | sample_rate | bit_depth
tools/convert/location_mode, tools/convert/folder, tools/convert/picker_dir
tools/extract/format, tools/extract/quality/<format_id>/bitrate, tools/extract/folder
```

## 12. Other cross-cutting points

- **Security**: child processes are started with argument lists, never through a shell. Nothing
  user-supplied can be read as an option: file paths are passed absolute (the builders reject relative
  ones), and the URL is passed in a file (`-a`). The app makes no network calls itself.
- **Qt object lifetime (PySide)**: connect signals to bound methods, not to lambdas or
  `functools.partial`. Found the hard way: when a callable connected to a *child's* signal holds the
  last reference to the child's *parent*, `deleteLater()` on the child drops that reference from inside
  Qt and the interpreter segfaults. A slot that needs to know which object fired uses `self.sender()`
  (see `JobRunner._job_of_sender`, `BinaryService._on_version`). `QTimer.singleShot(0, self, ...)` with
  the owner as context object is fine. This applies to every view that owns a `ProbeQueue`,
  `ProcessRunner` or dialog.
- **Unicode normalization**: see ADR 0008. Known limitation: because arguments arrive decomposed, a
  source or destination path with accented characters on a file system that is normalization-sensitive
  (some NFS or third-party mounts; not APFS, HFS+ or SMB) may not be found by the tools. Not handled.
- **Appearance**: Qt's native macOS style follows light/dark by itself. No style sheet with fixed colours.
- **Logging**: stdlib `logging` to stderr in v1. A log file under `~/Library/Logs` is added with the
  `.app` work, where stderr is no longer visible.
- **Resources**: anything shipped with the package is loaded with `importlib.resources`, never relative
  to the working directory.

## 13. Testing strategy

| Suite | Needs | Covers |
|---|---|---|
| `tests/unit` | pytest only | Argument lists for every format and quality (exact lists); progress parsers and ffprobe parsing against captured fixtures; classification rules against captured error text; `outputs` on `tmp_path` (finalize with conflicts, link fallback, sanitising); `locate` and `child_environment` with fake directories; prefs round-trip and fallback; **both pipelines**, driven by hand: `send()` fake `ProcessResult`s, assert the yielded specs and events, call `close()` mid-step and assert the partial and work directory are gone. Also the "no Qt in core" import test. |
| `tests/qt` | pytest-qt, `QT_QPA_PLATFORM=offscreen` | `ProcessRunner` and `JobRunner` against `tests/fakes/fake_tool.py`, a script that prints given lines, sleeps, spawns a grandchild, or ignores SIGTERM: cancel completes within 2 s, the grandchild is gone, `finished` fires once, `shutdown()` leaves nothing running. `ProbeQueue` ordering and concurrency limit. `SettingsStore` on an INI file in `tmp_path`. A few view tests for enabled/disabled states. |
| `tests/integration` (marker, skipped when a binary is absent) | real ffmpeg, ffprobe, yt-dlp; no network | Convert a generated sine file (`-f lavfi sine`) to each format and probe the result (covers the C2 checks, including 24-bit preservation); ffprobe on a non-audio file; `a.mp3` to MP3 in place (C4.2); extraction end to end from a local `file://` URL with `--enable-file-urls`. For extraction, one test must run ffmpeg **through `ProcessRunner`** (not `subprocess`, which does not decompose arguments) with a title such as `Café 한글 = ; #` and assert the tag read back by ffprobe equals the NFC original. |
| Manual checklist | network | One real public video; an invalid URL; a playlist URL; offline; quit during download. |

Run: `uv run pytest` (unit + qt), `uv run pytest -m integration`.

## 14. Not built, on purpose

Plugin discovery; a generic step/stage framework beyond the generator protocol; threads or thread
pools; a job queue or history; an abstraction over "any CLI tool"; a settings dialog; a model layer
between views and pipelines beyond the request dataclasses.
