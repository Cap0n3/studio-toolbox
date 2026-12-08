# 0003: Each child runs in its own session and is cancelled by process group

Status: accepted; implemented and confirmed (amended 2026-12-08)

## Context

Cancel must take effect within about 2 seconds and leave no tool process behind, including on quit
(C5.5, C5.7, E5.3, E5.5). yt-dlp starts children of its own: ffmpeg for some downloads and
post-processing, and deno for YouTube. `QProcess.terminate()` and `kill()` signal only the direct child.

## Options

1. **Signal only the direct child** and rely on yt-dlp to stop its own children. Not guaranteed,
   especially with SIGKILL.
2. **Own session per child, signal the group.** Start the child with `setsid` so it leads a process
   group; send signals with `os.killpg`.
3. **Walk the process tree** at cancel time (`ps -o pid,ppid`) and signal each descendant. Racy and more code.

## Decision

Option 2. `ProcessRunner` sets `QProcess.setUnixProcessParameters` with the `CreateNewSession` flag
(Qt 6.7 or later; PySide6 is currently 6.12). Cancel sends `SIGTERM` to the group, and `SIGKILL` to the
group 1.5 s later regardless of whether the direct child has already exited. The job finishes when
QProcess reports the child finished. Quit goes through the same cancel path after confirmation, with a
synchronous `shutdown()` on `aboutToQuit` as a backstop. `SIGINT` and `SIGTERM` to the app are routed to
`app.quit()`.

Children get stdin from the null device, and ffmpeg is always run with `-nostdin`.

## Consequences

- One mechanism covers ffmpeg, ffprobe, yt-dlp and whatever yt-dlp starts.
- Because children leave the terminal's process group, Ctrl-C in the launching terminal no longer
  reaches them; the app's own signal handling is therefore required, not optional.
- Not covered: the app being killed with `SIGKILL` or crashing hard. Children can survive and partial
  files remain. Accepted.
- **Confirmed** on PySide6 6.12.1: the call is
  `process.setUnixProcessParameters(QProcess.UnixProcessFlag.CreateNewSession)`. A test starts a fake
  tool with a grandchild, both ignoring `SIGTERM`, and both are gone within 2 s of cancel. The fallback
  (walking the process tree) is not needed.

## Amendments after implementation (2026-12-08)

- **The group is killed on every exit of the direct child**, not only on cancel. As soon as QProcess
  reports the child finished (success, failure or cancel), `SIGKILL` is sent to its group. The 1.5 s
  timer after `SIGTERM` still applies while the child is alive. Reason: a helper left behind by a tool
  that exited normally is as unwanted as one left after cancel. This is safe against hitting an
  unrelated process: a process-group id cannot be reused as a pid while the group has members, and if
  it has none the signal finds nothing. Consequence to remember: a tool that deliberately leaves a
  background process running cannot be used through `ProcessRunner`. None of ours does.
- **Every owner of child processes needs a synchronous `shutdown()`** called from
  `QApplication.aboutToQuit`: `JobRunner`, `ProbeQueue`, and `BinaryService` (its version checks are
  child processes too).
- **PySide lifetime rule**: slots connected to a `ProcessRunner`'s signals must be bound methods, not
  lambdas or `functools.partial`. A callable stored in the child's connections that holds the last
  reference to the child's parent makes `deleteLater()` on the child crash the interpreter. Use
  `self.sender()` to identify the source.
