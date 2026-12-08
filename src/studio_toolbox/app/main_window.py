"""The window shell: a sidebar of tools, one page per tool, quit handling."""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import QByteArray
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QListWidget,
    QMainWindow,
    QMessageBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from studio_toolbox.app.context import AppContext
from studio_toolbox.app.tool import ToolDefinition
from studio_toolbox.app.widgets.missing_tools_banner import MissingToolsBanner

_SIDEBAR_WIDTH = 190


class MainWindow(QMainWindow):
    """Knows nothing about any particular tool: it lays out what `tools` lists."""

    def __init__(
        self, context: AppContext, tools: Sequence[ToolDefinition], title: str = "Studio Toolbox"
    ) -> None:
        super().__init__()
        self._context = context
        self._tools = tuple(tools)
        self._settings = context.app_settings()
        self._closing_after_cancel = False
        self._close_without_asking = False
        self.setWindowTitle(title)

        self.sidebar = QListWidget()
        self.sidebar.setFixedWidth(_SIDEBAR_WIDTH)
        self.sidebar.setFrameShape(QFrame.Shape.NoFrame)
        self.sidebar.setSpacing(2)
        self.pages = QStackedWidget()
        for tool in self._tools:
            self.sidebar.addItem(tool.title)
            self.pages.addWidget(self._build_page(tool))
        self.sidebar.currentRowChanged.connect(self.pages.setCurrentIndex)

        central = QWidget()
        layout = QHBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.sidebar)
        layout.addWidget(self.pages, 1)
        self.setCentralWidget(central)

        self.resize(980, 680)
        self._restore_state()

    def _build_page(self, tool: ToolDefinition) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(12)
        layout.addWidget(MissingToolsBanner(self._context.binaries, tool.required_binaries))
        layout.addWidget(tool.create_view(self._context), 1)
        return page

    # -- remembered window state ------------------------------------------------

    def _restore_state(self) -> None:
        saved = self._settings.read()
        geometry = saved.get("geometry")
        if isinstance(geometry, str) and geometry:
            self.restoreGeometry(QByteArray.fromHex(geometry.encode("ascii", errors="ignore")))
        ids = [tool.id for tool in self._tools]
        last_tool = saved.get("last_tool")
        if ids:
            self.sidebar.setCurrentRow(ids.index(last_tool) if last_tool in ids else 0)

    def _save_state(self) -> None:
        values: dict[str, str | int] = {
            # Settings hold only strings and integers, hence hex.
            "geometry": bytes(self.saveGeometry().toHex().data()).decode("ascii"),
        }
        row = self.sidebar.currentRow()
        if 0 <= row < len(self._tools):
            values["last_tool"] = self._tools[row].id
        self._settings.write(values)

    # -- quitting ---------------------------------------------------------------

    def close_without_asking(self) -> None:
        """Close even if a job runs (SIGINT/SIGTERM). The job is stopped by the
        shutdown calls on QApplication.aboutToQuit."""
        self._close_without_asking = True
        self.close()

    def closeEvent(self, event: QCloseEvent) -> None:
        jobs = self._context.jobs
        if jobs.is_busy and not self._close_without_asking:
            if self._closing_after_cancel or not self._confirm_quit():
                event.ignore()
                return
            if jobs.is_busy:  # it may have ended while the question was open
                # Cancel first so pipelines clean up, and close when that is done.
                self._closing_after_cancel = True
                jobs.busy_changed.connect(self._close_when_idle)
                jobs.cancel()
                event.ignore()
                return
        self._save_state()
        event.accept()

    def _close_when_idle(self, busy: bool) -> None:
        if busy:
            return
        self._context.jobs.busy_changed.disconnect(self._close_when_idle)
        self._closing_after_cancel = False
        self.close()

    def _confirm_quit(self) -> bool:
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setText("A job is still running.")
        box.setInformativeText(
            "Quitting cancels it. Files already finished are kept; the file in progress is discarded."
        )
        quit_button = box.addButton("Cancel Job and Quit", QMessageBox.ButtonRole.DestructiveRole)
        keep_button = box.addButton("Keep Running", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(keep_button)
        box.exec()
        return box.clickedButton() is quit_button
