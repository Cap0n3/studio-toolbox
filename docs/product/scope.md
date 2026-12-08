# Studio Toolbox: Product Scope

Status: confirmed by the user on 2026-12-08. All assumptions previously marked [A] in this file and in the requirements files were approved as proposed, together with the rulings on the points raised by the software architect (bit depth, cover art, yt-dlp configuration, clean-up guarantees, deno, disk-full wording).
Source: the project brief in `CLAUDE.md` and the user's decisions of 2026-12-08.

## User

One person: the project owner, working on their own Mac. They are comfortable installing tools with Homebrew and know what the audio formats mean, but do not want to remember FFmpeg or yt-dlp command lines for routine jobs.

There are no other users in v1: no onboarding for novices, no accounts, no distribution to others.

## Problems

1. Converting audio files means recalling FFmpeg flags, typing paths, and repeating the command per file. It is slow for a job that should take seconds.
2. Getting the audio from an online video means recalling yt-dlp flags and, often, a second conversion step.
3. On the command line, progress is hard to read, failures are cryptic, and it is easy to overwrite a file by accident.

## Goals

- G1. Convert one or many audio files to a common format in a few clicks, without touching a terminal.
- G2. Turn a video URL into an audio file in the chosen format in one step.
- G3. Always show what is happening: progress, success, or a failure message that says what to do next.
- G4. Never lose or silently overwrite the user's files.
- G5. Remember the user's usual choices so repeat jobs need no setup.
- G6. Leave room for more tools later without reworking how the app is navigated.

## Non-goals (v1)

- Audio editing of any kind: trimming, fades, normalization, effects, merging, splitting.
- Downloading video (only audio is kept).
- Playlists, channels, or several URLs queued at once.
- Sites that need a login, cookies, or payment; DRM-protected content.
- Installing, bundling, or updating FFmpeg, yt-dlp, or deno. The user manages them with Homebrew.
- Honouring the user's personal yt-dlp configuration file. The app ignores it; only the app's own settings decide what an extraction does.
- Carrying embedded cover art over in conversion (text tags are carried). Roadmap: Should.
- Distribution to other people: signed or notarized app, installer, auto-update, App Store.
- Windows or Linux.
- Job history, saved presets, tag editing, cover-art editing.
- Any web server, REST API, database, account, or telemetry (fixed constraint from the brief).

## v1: the first usable version

v1 is done when the user can do both of the following on their own Mac, from the GUI alone, and prefers it to the terminal:

1. **Audio conversion**: add several files (file picker or drag and drop), choose an output format and quality, choose where the results go, start, watch progress, cancel if needed, and get correctly converted files. See `requirements/audio-conversion.md`.
2. **Audio extraction**: paste one video URL, choose an output format and quality, start, watch progress, cancel if needed, and get one audio file. See `requirements/audio-extraction.md`.

And these hold for both:

- Missing FFmpeg, ffprobe, or yt-dlp is detected and explained with the fix; the app never fails silently or crashes because of it. (yt-dlp also needs deno for YouTube; Homebrew installs it together with yt-dlp, so it needs no separate action from the user in the normal case.)
- No existing file is overwritten without the user having chosen that.
- No partial file and no tool process is left behind after a cancel, a failure, or a normal quit. This is not guaranteed if the app itself is force-killed or crashes: one hidden partial file or one orphaned tool process may then remain.
- Format, quality, and output location choices are remembered between launches.
- The window stays responsive while a job runs.

Also confirmed for v1:

- v1 is started from the project with a single command; a double-clickable `.app` in the Dock is a follow-up (roadmap: Should).
- The interface is in English and follows the macOS light/dark appearance.
- Only one job runs at a time across the whole app (a conversion batch or an extraction, not both).

## Product constraints for the architect

Listed in full in each requirements file. The cross-cutting ones:

- The two features are the first two "tools"; adding a third must not require redesigning the main window or its navigation.
- External tools are found on the user's machine, not shipped with the app; their absence or failure is a normal, handled state.
- Long-running work never blocks the interface, and can always be cancelled.
- All persisted state is user preferences only; no job data is stored.
