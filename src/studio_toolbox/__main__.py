"""Application entry point: `studio-toolbox` or `python -m studio_toolbox`."""

from __future__ import annotations

import logging
import signal
import sys

from PySide6.QtCore import QSettings, QTimer
from PySide6.QtWidgets import QApplication

from studio_toolbox.app.context import AppContext
from studio_toolbox.app.main_window import MainWindow
from studio_toolbox.runtime.binary_service import BinaryService
from studio_toolbox.runtime.job_runner import JobRunner
from studio_toolbox.runtime.settings import SettingsStore
from studio_toolbox.tools.registry import TOOLS

log = logging.getLogger(__name__)

# The preferences file name derives from these. They are fixed here so that
# saved preferences survive a later move to a packaged .app; do not change them.
ORGANIZATION_NAME = "Studio Toolbox"
ORGANIZATION_DOMAIN = "studiotoolbox.local"
APPLICATION_NAME = "Studio Toolbox"


def _quit_on_signals(app: QApplication, window: MainWindow) -> None:
    """Route SIGINT and SIGTERM to a normal quit, without the confirmation.

    Child processes run in their own sessions, so Ctrl-C in the launching
    terminal does not reach them; the app has to take them down itself, which
    the shutdown calls on aboutToQuit do. Python only runs signal handlers
    between bytecodes, which never happens while Qt's event loop is idle,
    hence the do-nothing timer.
    """

    def quit_now(*_: object) -> None:
        window.close_without_asking()
        app.quit()

    for signum in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, quit_now)
    wake_interpreter = QTimer(app)
    wake_interpreter.timeout.connect(_do_nothing)
    wake_interpreter.start(200)


def _do_nothing() -> None:
    pass


def main(settings: QSettings | None = None) -> int:
    """Run the app. `settings` replaces the user's preferences store (tests)."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    app = QApplication(sys.argv)
    app.setOrganizationName(ORGANIZATION_NAME)
    app.setOrganizationDomain(ORGANIZATION_DOMAIN)
    app.setApplicationName(APPLICATION_NAME)

    binaries = BinaryService(overrides=SettingsStore("binaries", settings))
    jobs = JobRunner(binaries)
    context = AppContext(binaries=binaries, jobs=jobs, settings=settings)
    window = MainWindow(context, TOOLS, title=APPLICATION_NAME)

    # Backstop for every way of quitting: nothing the app started survives it.
    # (Each view shuts down the probe queue it owns the same way.)
    app.aboutToQuit.connect(jobs.shutdown)
    app.aboutToQuit.connect(binaries.shutdown)
    _quit_on_signals(app, window)

    binaries.refresh()  # also fetches version strings, in the background
    window.show()
    log.info("Window shown")
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
