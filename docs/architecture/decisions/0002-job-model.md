# 0002: Jobs are Qt-free generator pipelines driven by one runner

Status: accepted; implemented (amended 2026-12-08, see end)

## Context

Both tools run external processes in sequence: conversion runs ffmpeg once per file; extraction runs
yt-dlp twice and ffmpeg once. Each needs progress, cancellation at any point, cleanup of partial files,
and one classified outcome. The sequencing logic (what runs next, what a failure means, what to clean
up) is where the bugs will be, so it should be testable without Qt and without the real tools.
Playlists and URL queues are the most likely next feature.

## Options

1. **A QObject per job type**, each wiring QProcess signals into its own state machine. Simple to start,
   but the sequencing is only testable through Qt, and cancellation and cleanup are re-implemented per job.
2. **A generic step framework**: step classes, a pipeline object, per-step hooks. Flexible, but a small
   framework to design and maintain for two jobs.
3. **Generator pipelines**: a job is a Python generator that yields `ProcessSpec` (run this) or a
   `JobEvent` (tell the UI), and receives a `ProcessResult`. One `JobRunner` drives any pipeline on
   QProcess.

## Decision

Option 3. Types live in `core/jobs.py`; pipelines in `tools/<name>/pipeline.py`; the only Qt code is
`runtime/job_runner.py` and `runtime/process.py`. Cleanup is `try/finally` inside the pipeline; the
runner cancels by killing the process and calling `generator.close()`. Every event carries an item
index and the outcome is a map of item outcomes, so a one-item job (v1 extraction) and a many-item job
(conversion batch, later playlists) have the same shape. One runner instance serves the whole app,
which is what enforces one job at a time.

Pipelines never wait for user input. Questions are asked before the job starts and travel in the request.

## Consequences

- Pipelines read top to bottom as the sequence they are, and are unit-tested by sending fake results.
- Cancellation, kill escalation and quit handling exist once, in the runner.
- Playlists do not change the model: the lookup step returns several entries and the pipeline loops.
- Dropping "one job at a time" means one runner per tool, nothing more. Parallel work inside one job
  (roadmap C3) would need the protocol extended to yield several specs; not designed for now.
- Trade-off accepted: generators with `send()` and `close()` are less familiar than classes with
  callbacks, and a pipeline must not swallow `GeneratorExit`. File operations in a pipeline (rename,
  removing a small temp directory) run on the GUI thread; they are short. A slow one (copying a large
  file across volumes) must not be added there.

## Amendments after implementation (2026-12-08)

- `JobOutcome` has a third field, `failure: Failure | None`. It is set only when the pipeline or one of
  its output parsers raised (kind `INTERNAL`, traceback in the details); `cancelled` is then false and
  items without an outcome were not completed. The original design said such a failure would be
  reported but gave it no place: it belongs to no item, so it cannot be an `ItemOutcome`. Views must
  handle three endings: completed, cancelled, broken.
- The first step of a job runs from the event loop after `JobRunner.start()` has returned, so a caller
  that connects to the handle immediately misses no event.
- Expected errors must not reach the runner as exceptions. In particular a pipeline catches `OSError`
  from its own file operations (`finalize`, writing work files) and turns it into an item failure with
  `failures.from_oserror`.
