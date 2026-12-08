# 0008: Free text reaches the tools in files, not in arguments

Status: accepted (2026-12-08, before extraction is built)

## Context

On macOS, QProcess converts every argument to decomposed Unicode (NFD) before starting the child.
Measured with PySide6 6.12.1: the argument `é한` arrives as `65 cc 81 e1 84 92 e1 85 a1 e1 86 ab`
instead of `c3 a9 ed 95 9c`. For paths this does not matter on APFS, HFS+ or SMB, which treat both
forms as the same name. It matters for text that a tool copies into a file or sends to a server:

- Extraction writes the video title and uploader as tags (E3.3). Passed as `-metadata title=...`, the
  tag was stored decomposed in all five formats (measured with ffmpeg 9.1). Decomposed tags look right
  in most players but do not compare equal to the same text typed or tagged elsewhere: searches,
  sorting, smart playlists and duplicate detection can miss them, and Hangul is stored as separate jamo.
- The URL goes to yt-dlp. A URL containing non-ASCII characters would be percent-encoded from the
  decomposed form and can address a different resource.

The stack fixes QProcess, and Qt offers no switch for this conversion.

## Options

1. **Accept decomposed tags.** No work; wrong data written into the user's files, invisibly.
2. **Avoid QProcess for these calls** (`subprocess`). Contradicts the stack and would need a second
   process-control path for cancellation.
3. **Keep such text out of the argument list**: tags in an ffmetadata file read by ffmpeg, the URL in
   a batch file read by yt-dlp. Arguments then contain only options, numbers and paths.
4. **Re-tag after conversion** with a library such as mutagen. A new dependency for what a text file does.

## Decision

Option 3.

- Tags: the pipeline writes `<work>/tags.txt` with `core.ffmpeg.ffmetadata_text(tags)`: first line
  `;FFMETADATA1`, then one `key=value` line per tag, UTF-8, with `\`, `=`, `;`, `#` and newline in
  values escaped by a backslash. ffmpeg gets `-f ffmetadata -i <work>/tags.txt` as its second input and
  `-map_metadata 1`. The `metadata: Mapping` parameter of `convert_args`, which emits `-metadata`
  arguments, is removed so it cannot be used by mistake; `convert_args` takes `metadata_file` instead.
- Extraction uses `-map_metadata 1` alone, not together with `-map_metadata 0`. When both are given
  ffmpeg keeps the first value it sees for a key (measured), so order would decide whether the site's
  embedded title or ours wins; taking only our file avoids the question and drops container junk tags.
- URL: the pipeline writes `<work>/url.txt` (the URL and a newline, UTF-8) and passes `-a <work>/url.txt`.
  This also removes any chance of a URL being read as an option.
- Conversion is not affected: it passes no free text, only `-map_metadata 0`.

Verified through QProcess on this machine: the title `Café 한글 Ångström = a; b # c \ d` and artist `Zoë`
given in an ffmetadata file read back identical and composed from MP3, M4A, FLAC, WAV and AIFF; yt-dlp
accepts `-a <file>` together with `--dump-single-json`.

## Consequences

- Tags written by extraction are byte-identical to what the site reported.
- Two small files per extraction, in the work directory that is already created and removed.
- Rule for later tools: any user- or site-supplied text destined for file contents or a network request
  goes through a file or stdin, never an argument. Paths and fixed option values stay as arguments.
- The check must be made through `ProcessRunner`: a test using `subprocess` passes even with the bug,
  because `subprocess` does not decompose.
- Trade-off accepted, known limitation: paths are still arguments and still decomposed. On a file system
  that distinguishes the two forms (some NFS or third-party mounts), a source or destination path with
  accented characters may not be found by ffmpeg. Not handled; no such volume is in use.
- Output file names from titles are unaffected: the final name is given by `finalize()` in Python, not
  by a tool.
