"""A scriptable stand-in for a command-line tool, for tests of the runtime layer.

Each argument is one action, performed in order:

    out:TEXT        write TEXT and a newline to stdout
    raw:TEXT        write TEXT to stdout as is ("\\r" and "\\n" escapes are expanded)
    err:TEXT        write TEXT and a newline to stderr
    sleep:SECONDS   sleep
    exit:CODE       exit with CODE
    kill-self       die from SIGKILL (looks like a crash to the parent)
    ignore-term     ignore SIGTERM from now on
    ids             print "pid=N pgid=N sid=N"
    spawn           start a child that sleeps for a minute; print "child=PID"
    spawn-stubborn  the same, but the child ignores SIGTERM
    env:NAME        print "NAME=value" from the environment
    stdin           print "stdin=" and whatever can be read from stdin
    touch:PATH      create an empty file

Running out of actions exits with 0.
"""

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

_SLEEPER = "import time; time.sleep(60)"
_STUBBORN_SLEEPER = (
    "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(60)"
)


def _spawn(code: str) -> None:
    # The child keeps the inherited stdout and stderr open, as the children of
    # a real tool do. It prints when it is ready so a test never signals it
    # before its handlers are installed.
    child = subprocess.Popen(
        [sys.executable, "-c", f"print('child-ready', flush=True); {code}"],
        stdin=subprocess.DEVNULL,
    )
    print(f"child={child.pid}", flush=True)


def main(actions: list[str]) -> int:
    for action in actions:
        name, _, value = action.partition(":")
        if name == "out":
            print(value, flush=True)
        elif name == "raw":
            sys.stdout.write(value.replace("\\r", "\r").replace("\\n", "\n"))
            sys.stdout.flush()
        elif name == "err":
            print(value, file=sys.stderr, flush=True)
        elif name == "sleep":
            time.sleep(float(value))
        elif name == "exit":
            return int(value)
        elif name == "kill-self":
            os.kill(os.getpid(), signal.SIGKILL)
        elif name == "ignore-term":
            signal.signal(signal.SIGTERM, signal.SIG_IGN)
        elif name == "ids":
            print(f"pid={os.getpid()} pgid={os.getpgid(0)} sid={os.getsid(0)}", flush=True)
        elif name == "spawn":
            _spawn(_SLEEPER)
        elif name == "spawn-stubborn":
            _spawn(_STUBBORN_SLEEPER)
        elif name == "env":
            print(f"{value}={os.environ.get(value, '')}", flush=True)
        elif name == "stdin":
            print(f"stdin={sys.stdin.read()}", flush=True)
        elif name == "touch":
            Path(value).touch()
        else:
            print(f"fake_tool: unknown action {action!r}", file=sys.stderr)
            return 64
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
