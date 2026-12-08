"""The entry point, run as the user runs it but without a visible window."""

import os
import signal
import subprocess
import sys

import pytest


LAUNCH = """
import sys
from PySide6.QtCore import QSettings
from studio_toolbox.__main__ import main
sys.exit(main(QSettings(sys.argv[1], QSettings.Format.IniFormat)))
"""


def start_app(settings_file) -> subprocess.Popen:
    """Start the real entry point, with preferences in a file instead of the user's own."""
    environment = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}
    process = subprocess.Popen(
        [sys.executable, "-c", LAUNCH, str(settings_file)],
        env=environment,
        stderr=subprocess.PIPE,
        text=True,
    )
    # The log line marks the point where the window is up and signals are handled.
    for line in process.stderr:
        if "Window shown" in line:
            return process
    process.wait(timeout=10)
    pytest.fail(f"The app exited with {process.returncode} before showing its window")


@pytest.mark.parametrize("signum", [signal.SIGINT, signal.SIGTERM])
def test_app_opens_a_window_and_quits_cleanly_on_signals(signum, tmp_path):
    settings_file = tmp_path / "settings.ini"
    process = start_app(settings_file)
    try:
        assert process.poll() is None  # still running: the event loop is up
        process.send_signal(signum)
        assert process.wait(timeout=10) == 0  # a normal quit, not death by signal
        assert "geometry" in settings_file.read_text()  # window state was saved on the way out
    finally:
        process.kill()
        process.stderr.close()
