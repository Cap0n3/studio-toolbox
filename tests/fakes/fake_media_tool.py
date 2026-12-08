"""Scriptable stand-ins for ffprobe, ffmpeg and yt-dlp, for tests of the runtime and views.

Run as `fake_media_tool.py <ffprobe|ffmpeg|yt-dlp> <the tool's arguments>`.

ffprobe and ffmpeg are scripted by the *source file*, which holds one JSON object, all
keys optional:

    {"probe":  {"sleep": 0, "exit": 0, "stdout": "<raw output>", "audio": true, "duration": 10},
     "ffmpeg": {"sleep": 0, "exit": 0, "stderr": "", "write": true}}

A file that is not JSON is treated by the fake ffprobe as not being audio.

yt-dlp is scripted by the JSON file named in STB_FAKE_YTDLP (optional), all keys optional:

    {"version": "2026.12.01",
     "lookup":   {"sleep": 0, "exit": 0, "stderr": "", "stdout": "<raw>", "info": {...}},
     "download": {"sleep": 0, "exit": 0, "stderr": "", "ext": "webm", "total": true,
                  "ffmpeg": {...script for the fake ffmpeg that converts the download...}}}

With STB_FAKE_LOG set, each run appends "<tool> start|end <file name or URL> <monotonic time>".
"""

import json
import os
import sys
import time


def note(tool: str, what: str, subject: str) -> None:
    log = os.environ.get("STB_FAKE_LOG")
    if log:
        with open(log, "a", encoding="utf-8") as file:
            file.write(f"{tool} {what} {os.path.basename(subject)} {time.monotonic()}\n")


def load(path: str) -> dict | None:
    try:
        with open(path) as file:
            script = json.load(file)
    except (OSError, ValueError):
        return None
    return script if isinstance(script, dict) else None


def ffprobe(args: list[str]) -> int:
    path = args[-1]
    note("ffprobe", "start", path)
    script = load(path)
    if script is None:
        print(f"{path}: Invalid data found when processing input", file=sys.stderr)
        print("{\n\n}")
        return 1
    probe = script.get("probe", {})
    time.sleep(probe.get("sleep", 0))
    if "stdout" in probe:
        sys.stdout.write(probe["stdout"])
    else:
        stream = {
            "codec_type": "audio",
            "codec_name": "pcm_s16le",
            "sample_fmt": "s16",
            "sample_rate": "44100",
            "channels": 2,
            "bits_per_sample": 16,
        }
        container = {"format_name": "wav"}
        if probe.get("duration", 10) is not None:
            container["duration"] = str(probe.get("duration", 10))
        streams = [stream] if probe.get("audio", True) else []
        json.dump({"streams": streams, "format": container}, sys.stdout)
    note("ffprobe", "end", path)
    return probe.get("exit", 0)


def ffmpeg(args: list[str]) -> int:
    source = args[args.index("-i") + 1]
    output = args[-1]
    note("ffmpeg", "start", source)
    script = (load(source) or {}).get("ffmpeg", {})
    with open(output, "wb") as file:
        file.write(b"partly written")
    print("out_time_us=N/A\nout_time_us=5000000\nprogress=continue", flush=True)
    time.sleep(script.get("sleep", 0))
    if script.get("stderr"):
        print(script["stderr"], file=sys.stderr)
    if script.get("exit", 0) == 0 and script.get("write", True):
        with open(output, "wb") as file:
            file.write(b"converted from " + os.path.basename(source).encode())
    elif not script.get("write", True):
        os.unlink(output)
    print("progress=end", flush=True)
    note("ffmpeg", "end", source)
    return script.get("exit", 0)


DEFAULT_INFO = {"_type": "video", "id": "fake1", "title": "Fake Video", "duration": 10,
                "uploader": "Fake Channel"}  # fmt: skip


def ytdlp(args: list[str]) -> int:
    script = load(os.environ.get("STB_FAKE_YTDLP", "")) or {}
    if "--version" in args:
        print(script.get("version", "2026.12.01"))
        return 0
    if "--dump-single-json" in args:
        with open(args[args.index("-a") + 1], encoding="utf-8") as file:
            url = file.read().strip()
        note("yt-dlp", "start", "lookup")
        lookup = script.get("lookup", {})
        time.sleep(lookup.get("sleep", 0))
        if lookup.get("stderr"):
            print(lookup["stderr"], file=sys.stderr)
        if lookup.get("exit", 0) != 0:
            print("null")
        elif "stdout" in lookup:
            sys.stdout.write(lookup["stdout"])
        else:
            print(json.dumps({**DEFAULT_INFO, **lookup.get("info", {})}, ensure_ascii=False))
        note("yt-dlp", "end", "lookup")
        return lookup.get("exit", 0)

    info = load(args[args.index("--load-info-json") + 1]) or {}
    note("yt-dlp", "start", "download")
    download = script.get("download", {})
    folder = args[args.index("-P") + 1]
    name = os.path.join(folder, "source." + download.get("ext", "webm"))
    with open(name + ".part", "w") as file:
        file.write("half a download")
    total = ', "total_bytes": 400' if download.get("total", True) else ""
    print("[download] Destination: " + name)
    print('STB {"status": "downloading", "downloaded_bytes": 100' + total + "}", flush=True)
    time.sleep(download.get("sleep", 0))
    if download.get("stderr"):
        print(download["stderr"], file=sys.stderr)
    if download.get("exit", 0) == 0:
        with open(name + ".part", "w") as file:
            json.dump({"ffmpeg": download.get("ffmpeg", {})}, file)
        os.rename(name + ".part", name)
        print('STB {"status": "finished", "downloaded_bytes": 400' + total + "}", flush=True)
    note("yt-dlp", "end", "download")
    return download.get("exit", 0)


if __name__ == "__main__":
    tool, arguments = sys.argv[1], sys.argv[2:]
    sys.exit({"ffprobe": ffprobe, "ffmpeg": ffmpeg, "yt-dlp": ytdlp}[tool](arguments))
