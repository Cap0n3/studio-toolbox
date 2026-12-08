# 0006: Outputs are written to a hidden partial file and claimed without overwriting

Status: accepted (initial design)

## Context

No existing file may be overwritten silently and sources are never modified (G4, C4, E4). Cancelled or
failed work must leave nothing behind (C5.5, E3.4). The conflict rule (auto-rename) is an unconfirmed
assumption; the user may prefer a prompt (roadmap S5).

## Options

1. **Pick a free final name up front and let ffmpeg write to it.** A half-written file sits under a
   real name while the job runs, and another program could take the name between check and write.
2. **Write in the system temp directory, move at the end.** Clean destination, but the move is a full
   copy when the destination is on another volume, which is slow for large lossless files and would
   block the GUI thread or need its own asynchronous step.
3. **Write to a hidden, uniquely named partial file in the destination folder, then claim the final
   name atomically.**

## Decision

Option 3, in `core/outputs.py`. ffmpeg writes `.<stem>.<8 hex>.partial.<ext>` in the destination
folder. On success `finalize()` tries `os.link(partial, candidate)` for `stem.ext`, `stem (1).ext`, ...;
`link` fails if the name exists, so nothing is ever replaced; then the partial is unlinked. Where hard
links are unsupported (exFAT, some network shares) it falls back to an existence check plus
`os.rename`. On failure or cancel the pipeline's `finally` deletes the partial.

`finalize()` takes a `ConflictPolicy`. v1 defines only `KEEP_BOTH`. A future "ask" behaviour is a
pre-start pass in the view that finds conflicts, asks once, and passes the chosen policy per item; the
pipeline itself stays non-interactive.

Only the extraction download uses the system temp directory (the download is small and is not the
final file).

## Consequences

- Both tools share one finishing path; the final name is chosen when the file is complete.
- Converting `a.mp3` to MP3 in the same folder cannot touch the source: the output never has that name.
- Disk-full and permission errors surface from ffmpeg on the destination volume, where they are true.
- Trade-off accepted: if the app is killed mid-job, one hidden partial file can remain in the
  destination folder. Nothing sweeps these up in v1.
- The final name is not known until the item finishes, so the list shows it on completion, not before.
