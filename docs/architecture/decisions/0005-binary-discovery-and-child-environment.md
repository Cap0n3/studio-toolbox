# 0005: Binaries are found in fixed Homebrew locations; children get an explicit environment

Status: accepted; implemented (amended 2026-12-08, see end)

## Context

ffmpeg, ffprobe and yt-dlp are installed by the user with Homebrew. The app is started by command in v1
and from Finder or the Dock later, where `PATH` is `/usr/bin:/bin:/usr/sbin:/sbin` and Homebrew is not
on it. A missing tool is a normal state that the user can fix while the app is open (C6.1, E6.1, E6.2).
yt-dlp in turn needs to find deno (a Homebrew dependency of yt-dlp, required for YouTube) and ffmpeg.

## Options

1. **Use the inherited `PATH`.** Works from a terminal, fails from Finder.
2. **Ask a login shell for its `PATH`** (`zsh -lc 'echo $PATH'`). Follows the user's setup, but is slow,
   depends on shell configuration, and can print anything.
3. **Search known directories**: an optional override, then `/opt/homebrew/bin`, then `/usr/local/bin`,
   then the inherited `PATH` as a last resort.

## Decision

Option 3, in `core/binaries.py` (pure, directories injectable for tests), wrapped by
`runtime/BinaryService` which holds the current status of each binary and can refresh it. Processes are
always started by absolute path.

Every child process gets an environment built by `child_environment()`: the Homebrew directories are
put at the front of `PATH`, and `PYTHONUTF8=1` is set. yt-dlp is also given `--ffmpeg-location`.

Path checks are synchronous file-system calls (startup, "Check again", every Start). Version strings
are fetched asynchronously at startup and on "Check again" and are used only in failure details.

## Consequences

- Behaviour is the same from a terminal and from Finder, so v1 needs no change for `.app` packaging.
- A tool installed somewhere unusual (MacPorts, Nix) is found only through `PATH` or the QSettings
  override `binaries/<name>/path`, which has no UI in v1.
- Trade-off accepted: the two Homebrew prefixes are hard-coded. They have been stable for years, and
  the list is one constant.
- "Present" means "an executable file exists at the path". A broken install is caught when a process
  fails to start or exits abnormally, and is reported through the normal failure path.

## Amendments after implementation (2026-12-08)

- `BinaryService.shutdown()` kills version checks still running and must be called from
  `aboutToQuit`, together with `JobRunner.shutdown()` and `ProbeQueue.shutdown()`.
- An override that is not an executable file is ignored, so a stale setting cannot hide a working
  Homebrew install.
- **deno** is not one of the located binaries and never blocks Start: only YouTube needs it, Homebrew
  installs it with yt-dlp, and yt-dlp decides what happens without it. yt-dlp with no deno on `PATH`
  reports `JS runtimes: none` (verbose output) and keeps running. The extraction view looks for a
  `deno` executable in the child `PATH` directories and puts the result in the failure details, so the
  case is diagnosable; a dedicated user message for it is a product choice, not required by this design.
