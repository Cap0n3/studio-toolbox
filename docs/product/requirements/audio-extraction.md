# Requirements: Audio Extraction from Online Video (v1)

Serves goals G2, G3, G4, G5 in `../scope.md`. The assumptions previously marked [A] in this file were confirmed by the user on 2026-12-08, along with the rulings now reflected in E2.3, E3.4, E3.6, E5.7, E6.1, E6.8, and E8.

## User story

As someone who has found a video whose audio I want, I want to paste its URL and get an audio file in my chosen format, so that I do not have to write a yt-dlp command and convert the result by hand.

## Requirements and acceptance criteria

### E1. Entering the URL

- E1.1 The user enters one URL by typing, pasting, or a "Paste" action that takes it from the clipboard.
- E1.2 v1 handles **one video per job**. Any site the installed yt-dlp supports without a login is accepted; the app does not keep its own list of sites.
- E1.3 If the URL points to a video inside a playlist, only that video is extracted. If it points to a playlist or channel only, the job does not start and the user is told playlists are not supported.
- E1.4 Start is available only when the field contains something that looks like an http(s) URL, the required tools are present, and no other job is running.

### E2. Output format and quality

- E2.1 The user picks an output format from the same list as audio conversion: **MP3, M4A (AAC), WAV, FLAC, AIFF**.
- E2.2 For MP3 and M4A the user picks a bitrate: 128, 192, 256, or 320 kbps. Default: MP3 at 320.
- E2.3 For WAV, FLAC, and AIFF there are no quality controls; the result keeps the source's sample rate and is always 16-bit.
- E2.4 The app always takes the best audio quality the site offers as its source. A short note makes clear that online audio is already lossy, so a lossless format gives a bigger file, not better sound.
- Checks:
  - extracting a known public video as MP3 at 192 yields one `.mp3` file that plays for the video's full duration;
  - extracting the same video as WAV, as FLAC, and as AIFF yields a 16-bit file each time.

### E3. Output location and naming

- E3.1 Results go to one folder the user chooses. Default: the user's Downloads folder.
- E3.2 The file is named after the video title, with characters that are not valid in file names removed or replaced (`Video Title.mp3`).
- E3.3 The video title is embedded as the title tag, and the uploader as artist, when the format can hold them.
- E3.4 Only the final audio file remains in the folder. No video file, temporary file, or partial download is left behind, in the chosen folder or anywhere else the app put it, after success, failure, cancellation, or a normal quit.
- E3.5 If the folder does not exist or is not writable, the job does not start and the user is told why.
- E3.6 Limit of the clean-up guarantee: E3.4 and "no tool process left" (E5.3, E5.5) hold for success, failure, cancel, and a normal quit. They are not guaranteed if the app itself is force-killed or crashes; in that case at most one hidden partial file or one orphaned tool process may remain. Files from earlier jobs are unaffected in every case.

### E4. Existing output file

- E4.1 Same rule as conversion: never overwrite silently; add a numeric suffix (`Video Title (1).mp3`).
- Check: extracting the same URL twice with the same settings yields two files, the first unchanged.

### E5. Running, progress, cancellation

- E5.1 After Start, the user sees, in order: that the video is being looked up; then its title and duration; then download progress as a percentage; then a "converting" stage; then done.
- E5.2 The window stays responsive throughout.
- E5.3 Cancel is available at every stage, takes effect within about 2 seconds, and leaves no files behind (E3.4).
- E5.4 On success the user sees the name of the created file and can reveal it in Finder.
- E5.5 Quitting normally during a job asks for confirmation; confirming cancels as in E5.3 and leaves no tool process running.
- E5.6 After a job ends (any outcome) the URL field is ready for the next URL without further clicks; format and folder stay as they were.
- E5.7 Force-kill or crash of the app is outside E5.3 and E5.5; see E3.6.
- Check: cancel during download and again during converting; each time the chosen folder (including hidden files) is unchanged from before Start, and no yt-dlp or FFmpeg process started by the app is running.

### E6. Errors

Each case shows a short message in plain language saying what happened and what to do, with the tool's raw output available behind a "Details" disclosure. None closes the app or blocks the next job.

- E6.1 **yt-dlp missing**: detected at app start and when Start is pressed. The message names the tool and gives `brew install yt-dlp`. Extraction cannot start until it is found; "Check again" re-detects without a restart. yt-dlp additionally needs **deno** at run time for YouTube. Homebrew installs deno together with yt-dlp, so that one command covers it and the user has no separate step in the normal case; the app does not ask the user to install deno.
- E6.2 **FFmpeg missing**: same treatment with `brew install ffmpeg`, because extraction needs it to produce the chosen format.
- E6.3 **Not a URL**: Start stays disabled (E1.4); no error dialog.
- E6.4 **URL not supported, or no video found there**: "No video was found at this address."
- E6.5 **Video unavailable** (private, removed, region-blocked, needs login or age confirmation): says the video is not publicly available; v1 offers no login.
- E6.6 **Network failure** (offline at start, or connection lost mid-download): says the connection failed and that the user can try again. Retrying is a manual Start; v1 does not resume partial downloads.
- E6.7 **Site changed and yt-dlp is out of date** (the most common real-world failure): when the failure is not recognised as one of the above, the message suggests updating with `brew upgrade yt-dlp`, and the installed yt-dlp version is visible in the details. An out-of-date warning printed by yt-dlp during a job that otherwise succeeds is not a failure and does not change the job's outcome.
- E6.8 **Disk full or not writable mid-job**: the message names the location that is actually affected, and partial files are removed.
  - During the download stage the audio is held in the system's temporary storage, not in the chosen output folder. If space runs out there, the message says the Mac's temporary storage (system disk) is full and must not say the output folder is full.
  - When the final file is being written, the message names the chosen output folder and says whether it is full or not writable.
  - Check: with the output folder on a volume that has free space and the system temporary volume full, the message refers to the system's temporary storage; with an output folder made read-only after Start, the message names that folder.

### E7. Remembered preferences

Remembered between launches: output format, bitrate per lossy format, output folder. These are separate from the conversion feature's settings.

Not remembered: the URL, past extractions.

- Check: set M4A / 256 / a chosen folder, quit, relaunch; the same choices are preselected.
- If the remembered folder no longer exists, the app falls back to Downloads and says so.

### E8. The user's own yt-dlp configuration

- E8.1 The app ignores the user's personal yt-dlp configuration file. What an extraction does is decided only by the choices made in the app; the file is neither read nor changed, and still applies when the user runs yt-dlp in a terminal.
- Check: with a personal yt-dlp configuration that sets a different output folder, file name pattern, and audio format, an extraction from the app still produces the format, name (E3.2), and folder chosen in the app.

## Out of scope for v1

Playlists and channels, several URLs queued, keeping the video, choosing a time range, logins/cookies, "keep original audio without re-encoding", subtitles, thumbnails as cover art, bit-depth choice for lossless formats, honouring the user's yt-dlp configuration file, updating yt-dlp from inside the app. See `../roadmap.md`.

## Responsible use

The user is responsible for having the right to download what they extract. The app is a personal tool, adds no circumvention of its own, and does not support DRM-protected or login-only content.

## Constraints for the architect

- Extraction depends on two external tools at once (yt-dlp and FFmpeg); both must be present, and a failure in either stage must be reported as one job outcome. deno is a further dependency of yt-dlp for YouTube, expected to arrive with the Homebrew install of yt-dlp.
- The format list is a product requirement, not a statement about what yt-dlp can output directly. If a listed format needs an extra conversion step, that is acceptable as long as E3.4 and E5.1 hold.
- Failures must be classified into the cases in E6 from the tool's behaviour. This is inherently approximate and yt-dlp's messages change between versions; unclassified failures must fall through to E6.7 with raw details, never to a blank or generic "error".
- Download size and duration are sometimes unknown; show indeterminate progress rather than a wrong percentage.
- Cancellation must stop every process started for the job and clean up temporary files, including on normal app quit. Force-kill and crash of the app are outside the guarantee (E3.6).
- Network access happens only through yt-dlp, and only when the user presses Start. The app itself makes no network calls.
- Tool discovery must not depend on the terminal environment (same constraint as conversion).
- Playlists and a URL queue are the most likely next additions; the job model should not assume "exactly one URL forever".

## Open questions

1. For the architect: if deno is absent despite the Homebrew install (not the normal case), what does the user see for a YouTube URL? Product expectation until answered: it falls through to E6.7 with raw details, and no separate deno check is required in v1.

Settled on 2026-12-08: playlists are out of v1 (roadmap S2); "Original audio, no re-encoding" is not a v1 format option (roadmap S3); the default folder is Downloads.
