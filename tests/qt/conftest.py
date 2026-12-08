import os
import signal

import pytest


def is_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


@pytest.fixture
def pids():
    """Collects process ids a test learned about, and makes sure none survives it."""
    collected: list[int] = []
    yield collected
    for pid in collected:
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def parse_pid(lines: list[str], prefix: str) -> int:
    """Return N from the first line that starts with `prefix` (e.g. "child=")."""
    line = next(line for line in lines if line.startswith(prefix))
    return int(line[len(prefix) :].split()[0])
