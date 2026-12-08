# Requirements: Audio Conversion (v1)

Serves goals G1, G3, G4, G5 in `../scope.md`. The assumptions previously marked [A] in this file were confirmed by the user on 2026-12-08, along with the rulings now reflected in C2.3, C2.5, and C5.9.

## User story

As the owner of a folder of audio files, I want to drop them into the app, pick a target format, and get converted copies, so that I do not have to write an FFmpeg command per file.

## Requirements and acceptance criteria

### C1. Adding input files

- C1.1 The user can add files with a file picker that allows selecting several files at once.
- C1.2 The user can add files by dragging them from Finder onto the conversion view. Dropping a folder adds the files directly inside it (not subfolders).
- C1.3 Added files appear in a list showing file name, duration, and source format. Adding more files appends to the list; a file already in the list is not added twice.
- C1.4 The user can remove one file from the list, or clear the whole list, while no job is running.
- C1.5 Any file in which an audio stream is found is accepted, including video files (their audio is converted). A file with no readable audio is not added; the user is told which files were skipped and why, in one message for the whole drop, not one dialog per file.

### C2. Output format and quality

- C2.1 The user picks one output format for the whole list: **MP3, M4A (AAC), WAV, FLAC, AIFF**.
- C2.2 For MP3 and M4A the user picks a bitrate: 128, 192, 256, or 320 kbps. Default 320 for MP3, 256 for M4A.
- C2.3 For WAV, FLAC, and AIFF the user picks sample rate (Same as source, 44.1 kHz, 48 kHz) and bit depth (Same as source, 16-bit, 24-bit). Default: Same as source for both. "Same as source" for sample rate keeps the source's rate. "Same as source" for bit depth means:
  - the source is integer PCM (for example WAV, AIFF, FLAC): its bit depth is kept, up to 24-bit; a source deeper than 24-bit produces 24-bit;
  - the source is lossy (for example MP3, AAC), floating-point, or of unknown bit depth: the result is 16-bit.
- C2.4 Only the quality controls that apply to the chosen format are shown.
- C2.5 Channel layout is left as in the source. Text tags (title, artist, album and similar) are carried over when the target format can hold them. Embedded cover art is not carried over in v1: the converted file has no cover image, and the source file keeps its own (C4.2).
- Checks:
  - a 48 kHz/24-bit WAV converted to FLAC with defaults yields a 48 kHz/24-bit FLAC;
  - a 16-bit WAV converted to AIFF with defaults yields a 16-bit AIFF;
  - an MP3 converted to WAV with defaults yields a 16-bit WAV at the MP3's sample rate;
  - a 32-bit float WAV converted to FLAC with defaults yields a 16-bit FLAC;
  - converting to MP3 at 192 yields a file that reports about 192 kbps;
  - an MP3 with title, artist, album, and an embedded cover image converted to M4A yields a file showing the same title, artist, and album and no cover image.

### C3. Output location and naming

- C3.1 The user chooses between "Same folder as each source file" (default) and "A folder I choose".
- C3.2 The output name is the source name with the new extension (`take1.wav` becomes `take1.mp3`).
- C3.3 If the destination folder does not exist or cannot be written to, the job does not start and the user is told why.

### C4. Existing output file

- C4.1 An existing file is never overwritten silently. If the target name is taken, the new file gets a numeric suffix: `take1 (1).mp3`, then `take1 (2).mp3`.
- C4.2 The source file is never modified or deleted, including when source and target have the same format and folder.
- Check: converting `a.mp3` to MP3 in the same folder leaves `a.mp3` byte-identical and creates `a (1).mp3`.

### C5. Running, progress, cancellation

- C5.1 Start is available only when the list is non-empty, the required tools are present, and no other job is running.
- C5.2 Files are converted one after another, in list order.
- C5.3 Each file shows a state: waiting, converting (with percentage), done, failed, or cancelled. An overall indicator shows "n of m files".
- C5.4 The window stays responsive during a job: it can be moved, resized, and scrolled.
- C5.5 Cancel stops the current file within about 2 seconds and does not start the remaining ones. The partial output of the interrupted file is removed; files already finished are kept.
- C5.6 While a job runs, the list, format, and location controls cannot be changed.
- C5.7 Quitting the app normally while a job runs asks for confirmation; confirming cancels the job as in C5.5 and leaves no tool process running in the background.
- C5.8 When the batch ends, the user sees a summary (for example "7 converted, 1 failed") and can re-run only after changing the list or settings, or by starting again explicitly.
- C5.9 Limit of the clean-up guarantee: "no partial output left" and "no tool process left" (C5.5, C5.7, C6.2, C6.3) hold for cancel, for a failed file, and for a normal quit. They are not guaranteed if the app itself is force-killed or crashes; in that case at most one hidden partial file or one orphaned tool process may remain. Finished files and source files are unaffected in every case.
- Check: cancel mid-file, then quit; the destination folder (including hidden files) contains only the files finished before the cancel, and no FFmpeg process started by the app is running.

### C6. Errors

- C6.1 **FFmpeg or ffprobe missing**: detected when the app starts and again when Start is pressed. The user sees which tool is missing and the exact command to install it (`brew install ffmpeg`). Conversion cannot be started until it is found. A "Check again" action re-detects without restarting the app. Conversion needs neither yt-dlp nor deno; their absence does not block it.
- C6.2 **Unsupported or corrupt file**: rejected when added (C1.5). If it fails only during conversion, that file is marked failed with a short readable reason, its partial output is removed, and the batch continues with the next file.
- C6.3 **Disk full or destination not writable mid-job**: the file is marked failed with that reason; the batch stops, since the remaining files would fail the same way.
- C6.4 Every failure offers a way to see the tool's raw output (for example a "Details" disclosure), so problems the app did not anticipate can still be diagnosed.
- C6.5 No error closes the app or leaves it unable to start a new job.

### C7. Remembered preferences

Remembered between launches: output format; quality settings per format; output location mode and chosen folder; the folder last used in the file picker.

Not remembered: the file list, job results.

- Check: set FLAC / 44.1 kHz / chosen folder, quit, relaunch; the same choices are preselected.
- If the remembered folder no longer exists, the app falls back to "Same folder as each source file" and says so.

## Out of scope for v1

Per-file format settings, parallel conversion, recursive folder import, editing (trim, normalize, fade), carrying over embedded cover art, tag or cover-art editing, Opus/OGG and other formats, saved presets. See `../roadmap.md`.

## Constraints for the architect

- Accepting a file requires inspecting it before conversion (duration and format are shown in the list, and progress needs the duration). Adding 100 files at once must not freeze the window.
- Percentage progress must be derivable for every supported input; if a file's duration is unknown, show indeterminate progress rather than a wrong number.
- Cancellation must terminate the external process reliably, including on normal app quit. Force-kill and crash of the app are outside the guarantee (C5.9).
- The tools are installed by Homebrew and the app may later be launched from Finder or the Dock, where the shell's search path is not available. Tool discovery must not depend on the terminal environment.
- The format list will grow; adding a format should not require redesigning the view.

## Open questions

None. The three earlier questions were settled on 2026-12-08: the five-format list stands (Opus/OGG is roadmap S6), auto-rename stands (a per-conflict choice is roadmap S5), and the default output location is the source folder.
