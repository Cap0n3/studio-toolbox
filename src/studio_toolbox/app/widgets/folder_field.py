"""Shows a chosen folder and lets the user pick another."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QLineEdit, QPushButton, QWidget


class FolderField(QWidget):
    changed = Signal()  # the user chose a different folder

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._folder: Path | None = None
        self.path_edit = QLineEdit()
        self.path_edit.setReadOnly(True)
        self.path_edit.setPlaceholderText("No folder chosen")
        self.choose_button = QPushButton("Choose…")
        self.choose_button.clicked.connect(self.choose)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.path_edit, 1)
        layout.addWidget(self.choose_button)

    def folder(self) -> Path | None:
        return self._folder

    def set_folder(self, folder: Path | None) -> None:
        """Set the folder without emitting `changed`."""
        self._folder = folder
        self.path_edit.setText(str(folder) if folder is not None else "")
        self.path_edit.setToolTip(str(folder) if folder is not None else "")

    def choose(self) -> None:
        folder = self._ask_folder()
        if folder is not None and folder != self._folder:
            self.set_folder(folder)
            self.changed.emit()

    def _ask_folder(self) -> Path | None:
        start = str(self._folder) if self._folder is not None else str(Path.home())
        chosen = QFileDialog.getExistingDirectory(self, "Choose Output Folder", start)
        return Path(chosen) if chosen else None
