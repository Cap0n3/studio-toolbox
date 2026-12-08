# Studio Toolbox

A small macOS desktop app with two tools, built as a graphical frontend for
FFmpeg and yt-dlp:

- **Convert Audio**: add files or folders (picker or drag and drop), choose MP3,
  M4A, WAV, FLAC or AIFF with its quality settings, choose where the results
  go, convert, and cancel if needed.
- **Extract from Video**: paste the address of one online video and get its
  audio as a file in the chosen format, named and tagged after the video.

Existing files are never overwritten (a new file gets ` (1)`, ` (2)`, ...),
sources are never modified, and a cancelled or failed job leaves no partial
files or tool processes behind. See `docs/product/` for the requirements and
`docs/architecture/` for the design.

## Prerequisites

```sh
brew install ffmpeg yt-dlp uv
```

Homebrew installs deno together with yt-dlp; yt-dlp needs it for YouTube.
Python 3.13 or later is required; `uv` fetches it if needed. Sites change
often, so keep yt-dlp current with `brew upgrade yt-dlp` (the app reminds you
when yours is more than 90 days old).

## Run

```sh
uv run studio-toolbox
```

## Test

```sh
uv run pytest                  # unit and Qt tests; headless, no window opens
uv run pytest -m integration   # real ffmpeg, ffprobe and yt-dlp; no network
```

The Qt tests set `QT_QPA_PLATFORM=offscreen` themselves. Integration tests are
skipped when the tools they need are not installed. They cover both tools end
to end, including extraction from a local `file://` address, so no test needs
the network.

## Manual checks

Automated tests cannot see the screen or use the network. These have not been
done by anyone yet; run through them once on your Mac.

Appearance and native dialogs:

- [ ] The window looks right in light mode and in dark mode (switch in System
      Settings while the app is open), on both pages.
- [ ] "Add Files…" opens the macOS file picker, allows selecting several files,
      and reopens in the folder used last time.
- [ ] Dragging files and a folder from Finder onto the conversion page adds
      them (a folder adds the files directly inside it).
- [ ] "Choose…" opens the folder picker on both pages.
- [ ] "Show in Finder" after an extraction reveals the new file.
- [ ] Closing the window or pressing Cmd+Q while a job runs asks for
      confirmation; "Keep Running" continues, "Cancel Job and Quit" quits and
      leaves no partial file and no ffmpeg or yt-dlp process (check with
      `pgrep -fl "ffmpeg|yt-dlp"`).
- [ ] Cmd+Q with no job running quits at once; the window size and the
      selected tool are restored on the next launch.
- [ ] The window can be moved, resized and scrolled while a job runs.

Extraction over the network:

- [ ] A public video: paste its address, extract as MP3 at 192; the file plays
      for the video's full length and shows the title and uploader as tags.
- [ ] A video whose title has accents or Hangul (for example "Café 한글"): the
      file name and the title tag show the characters correctly.
- [ ] The same video as WAV, FLAC and AIFF: each file is 16-bit.
- [ ] A playlist or channel address: refused with "Playlists are not supported".
- [ ] An address with no video (for example `https://example.com/`): "No video
      was found at this address."
- [ ] With Wi-Fi off: "The connection failed…"; turning it back on and pressing
      Extract Audio again works.
- [ ] Cancel during the download and again during converting: the output
      folder is unchanged each time.
- [ ] Quit (confirming) during a download: nothing is left in the output
      folder and no yt-dlp process remains.

## Layout

```
src/studio_toolbox/
  core/      pure Python, no Qt: arguments, parsers, file naming, failures, job types
  runtime/   QtCore only: processes, job runner, probe queue, tool discovery, settings
  app/       window shell and shared widgets
  tools/     one package per tool: convert, extract
tests/
  unit/         plain pytest
  qt/           pytest-qt against the stand-in tools in tests/fakes/
  integration/  real ffmpeg, ffprobe and yt-dlp, offline
  fixtures/     captured tool output
```
