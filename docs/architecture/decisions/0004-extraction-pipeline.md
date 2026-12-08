# 0004: Extraction: yt-dlp looks up and downloads, the app runs ffmpeg

Status: accepted; not built yet (amended 2026-12-08 before implementation)

## Context

Extraction must show lookup, title and duration, download percentage, a converting stage, then done
(E5.1); refuse playlist-only URLs before starting (E1.3); produce the same five formats as conversion
(E2.1); and leave only the final file (E3.4). yt-dlp can convert by itself with `-x --audio-format`.

## Options

1. **One yt-dlp call with `-x --audio-format`.** Least code. But: yt-dlp's audio formats do not include
   AIFF; the conversion stage reports no percentage; bitrate, tags and naming would follow yt-dlp's
   rules instead of the conversion tool's; a playlist-only URL is discovered only after the download
   has begun; and no-overwrite naming would have to be done around yt-dlp's own file handling.
2. **Three steps in one pipeline**: yt-dlp lookup (JSON), yt-dlp download of the best audio into a
   private work directory, then ffmpeg run by the app with the shared `convert_args`.

## Decision

Option 2.

- Lookup: `--dump-single-json --flat-playlist --no-playlist -a <work>/url.txt` (the URL is passed in a
  file, see ADR 0008). `_type == "playlist"` ends the job with
  "playlists are not supported"; otherwise title and duration are shown.
- Download: `--load-info-json` with the lookup result (no second site lookup), `-f bestaudio/best`,
  into a `tempfile.mkdtemp()` directory, with `--newline --progress --progress-template` emitting one
  prefixed JSON object per line.
- Convert: ffmpeg from the downloaded file to a hidden partial file in the destination folder, then the
  shared no-overwrite `finalize` (ADR 0006). Title and uploader are given to ffmpeg in an ffmetadata
  file with `-map_metadata 1` (ADR 0008); tags inside the downloaded file are not carried.
- Both yt-dlp calls use `--ignore-config`, `--color never`, `--ffmpeg-location`. Warnings are not
  suppressed (changed from the first version of this record): they land in stderr and therefore in
  "Details", which is where yt-dlp says that it is over 90 days old or has no JavaScript runtime.
  Classification matches only lines beginning with `ERROR:`.
- The work directory is created before the lookup, since the lookup already reads `url.txt` from it.
- The app, not yt-dlp, derives the file name from the title.

Verified with yt-dlp 2026.08.19 against a local `file://` URL in an empty environment: single-line JSON
from the lookup, download from `--load-info-json`, JSON progress lines.

## Consequences

- One definition of formats, quality, tagging and naming for both tools; AIFF and any later format work
  in extraction for free.
- Real percentage in the converting stage; the lookup step is where a playlist would later be expanded
  into items (roadmap S2), and "original audio, no re-encoding" (S3) is the same pipeline minus the
  last step.
- The download work directory is on the system temp volume, so disk-full during download refers to that
  volume; the user message for `DISK_FULL` should not name the destination folder as the culprit.
- `--ignore-config` means a personal yt-dlp configuration file (proxy, cookies) has no effect inside the
  app. Chosen for predictable behaviour; reversing it is deleting one flag.
- Trade-off accepted: three process launches instead of one, and the app depends on the shape of
  yt-dlp's info JSON (`_type`, `title`, `duration`, `uploader`) and on `--load-info-json`. If the latter
  misbehaves for some site, the download step can take the URL again at the cost of a second lookup.
