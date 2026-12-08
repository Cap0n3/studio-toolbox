# Studio Toolbox: Roadmap

Prioritization for a single-user personal tool. "Must" is v1 as defined in `scope.md`. The assumptions these placements rested on were confirmed by the user on 2026-12-08. Item numbers are stable identifiers; the suggested build order of the Should group is given below its table.

## Must (v1)

| # | Item | Why here |
|---|------|----------|
| M1 | App window with navigation between tools, two tools present | Everything else lives in it; getting navigation right now is what makes later tools cheap (G6). |
| M2 | Detection of FFmpeg, ffprobe, yt-dlp, with install instructions and "Check again" | Without the tools nothing works, and a silent failure on first launch would be the worst first impression. deno, which yt-dlp needs for YouTube, comes with the Homebrew install of yt-dlp and needs no separate instruction. |
| M3 | Audio conversion: multi-file add (picker and drag and drop), five formats, quality options, output location, sequential batch | The core of problem 1. Batch and drag and drop are in v1 because single-file conversion barely beats the terminal. Text tags are carried over; embedded cover art is not (S7). |
| M4 | Audio extraction: one URL to one audio file in the chosen format | The core of problem 2. One URL is the smallest version that removes the two-step terminal routine. |
| M5 | Progress, cancellation, and clean-up of partial files for both tools | Downloads and batches take long enough that an app without them feels broken (G3). Clean-up covers cancel, failure, and normal quit; not force-kill or crash of the app. |
| M6 | No silent overwrite (auto-rename) and source files never modified | Data loss is the one failure a personal tool cannot be forgiven for (G4). |
| M7 | Readable error messages for the cases in C6 and E6, with raw details available | The tools fail in routine ways (bad URL, stale yt-dlp, network); unreadable errors send the user back to the terminal. |
| M8 | Remembered format, quality, and output location | Repeat use is the whole point; re-entering settings each launch erases the time saved (G5). |

## Should (next, after v1 is in daily use)

| # | Item | Why here and not in v1 |
|---|------|------------------------|
| S1 | Double-clickable `.app` (Dock, Finder launch) | High everyday value, but not needed to prove the two features work, and packaging has its own risks. Needs architect input on effort. |
| S2 | Playlists and several URLs queued | Likely the first thing missed in real use, but multiplies the error and progress cases; better built on a proven single-URL flow. |
| S3 | "Original audio, no re-encoding" option for extraction | Fastest and loses no quality; deferred because the unpredictable output file type needs a clear presentation. |
| S4 | "Reveal in Finder" for conversion results, and a system notification when a long job ends | Small conveniences; the job is usable without them. (Reveal for extraction is already in v1, E5.4.) |
| S5 | Choice on name conflict (Replace / Keep both / Skip) as a preference | Auto-rename is safe; a choice is only worth adding if renamed duplicates prove annoying. |
| S6 | More formats: Opus, OGG Vorbis, ALAC | Cheap once the format list exists; not in v1 to keep the first interface small. |
| S7 | Carrying embedded cover art over in conversion, when the target format can hold it | Ruled out of v1 on 2026-12-08 (C2.5). Should rather than Could: a converted copy that silently lacks the cover its source had is an incomplete result that the user will notice in any music player, and there is no workaround inside the app. Not Must: the audio and text tags are correct, the source keeps its cover, and nothing is lost (G4 holds). Needs architect input on effort per target format. |
| S8 | A visible notice when the installed yt-dlp looks old, with `brew upgrade yt-dlp`; tool versions shown (was C6) | Moved up from Could on 2026-12-08. The yt-dlp on the user's own machine was already more than 90 days old when the architect checked, so a stale yt-dlp is the actual state of this Mac, not a hypothetical. Telling the user before a job fails is better than explaining afterwards. Not Must: v1 already points to the fix when a job fails (E6.7), a working but old yt-dlp does not block anything, and v1 is being built now. |

Suggested build order: S8, S1, S7, S2, S3, S4, S5, S6. S8 first because it is small and prevents the most common extraction failure; S7 ahead of the larger items because it completes a v1 feature rather than adding a new one. If the architect reports S7 as costly, it drops behind S2 and S3.

## Could (when a real need shows up)

| # | Item | Why here |
|---|------|----------|
| C1 | Saved presets (named format and quality combinations) | Remembered last-used settings cover most of this for one user. |
| C2 | Recursive folder import, and mirroring the folder structure in the output | Useful for large libraries; no evidence yet that the user converts whole trees. |
| C3 | Parallel conversion of several files | Only matters for very large batches; adds complexity to progress and cancellation. |
| C4 | Simple processing: trim, loudness normalization, sample-rate presets | First step from "converter" toward "toolbox"; each is a small product in itself and should be requested, not guessed. |
| C5 | Thumbnail as cover art; time-range extraction; bit-depth choice for lossless extraction | Nice for extraction; none blocks the main use. |
| C7 | Further tools (for example audio file inspection, video conversion) | The reason for G6; which tool comes first should follow the user's actual needs. |

(C6 moved to Should as S8.)

## Won't (for now)

| Item | Why not |
|------|---------|
| Bundling or auto-installing FFmpeg, yt-dlp, and deno | The user already manages them with Homebrew; bundling adds size, licensing, and update work for no gain to one user. |
| Honouring the user's personal yt-dlp configuration file | Ruled on 2026-12-08: the app ignores it, so that results depend only on what is chosen in the app and the requirements stay verifiable. |
| Clean-up guarantees after force-kill or crash of the app | Ruled on 2026-12-08: at most one hidden partial file or orphaned process may remain; accepted for a personal tool. |
| Signed/notarized distribution, installer, auto-update, App Store | Only needed for other users; the app is personal for now. |
| Windows and Linux | The brief is macOS only. |
| Logins, cookies, DRM-protected or paid content | Legal and maintenance risk with no stated need. |
| Keeping the downloaded video | The brief is about audio; video download is a different product. |
| Job history, library management, accounts, sync, telemetry | Needs stored data the brief rules out (no database), and solves no stated problem. |
| Full audio editor (waveform, multi-track) | Dedicated tools exist; this app is a front end for CLI tools. |

## Needed from the architect

- Effort and risk of S1 (`.app` packaging). If it is cheap, it should move into v1; if it constrains how tools are located or launched, that must be known before v1 is built.
- Whether S2 (playlists/queue) changes the job model enough that v1 should be shaped for it from the start.
- Effort of S7 (cover art) per target format, to confirm its place in the build order.
- Effort of S8 (yt-dlp age notice). If it is close to free given what v1 already does to detect the tool and read its version, say so; it could then be offered to the user as a late v1 addition.
- What the user sees for a YouTube URL if deno is absent despite the Homebrew install (open question in `requirements/audio-extraction.md`).
