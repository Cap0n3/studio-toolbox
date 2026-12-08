"""A message with optional raw details behind a disclosure."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from studio_toolbox.core.failures import Failure


class FailureView(QFrame):
    """Shows one message at a time; hidden while there is nothing to say.

    Used for failures (message plus the tool's raw output under "Details") and
    for plain notices, which are the same thing without the details.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.StyledPanel)

        self.heading_label = QLabel()
        heading_font = self.heading_label.font()
        heading_font.setBold(True)
        self.heading_label.setFont(heading_font)
        self.heading_label.setTextFormat(Qt.TextFormat.PlainText)

        self.message_label = QLabel()
        self.message_label.setWordWrap(True)
        self.message_label.setTextFormat(Qt.TextFormat.PlainText)
        self.message_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        self.details_button = QToolButton()
        self.details_button.setText("Details")
        self.details_button.setCheckable(True)
        self.details_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.details_button.setArrowType(Qt.ArrowType.RightArrow)
        self.details_button.setAutoRaise(True)
        self.details_button.toggled.connect(self._on_details_toggled)

        self.details_text = QPlainTextEdit()
        self.details_text.setReadOnly(True)
        self.details_text.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.details_text.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.details_text.setMaximumHeight(160)
        self.details_text.setVisible(False)

        button_row = QHBoxLayout()
        button_row.addWidget(self.details_button)
        button_row.addStretch(1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(6)
        layout.addWidget(self.heading_label)
        layout.addWidget(self.message_label)
        layout.addLayout(button_row)
        layout.addWidget(self.details_text)
        self.clear()

    def show_failure(self, failure: Failure, heading: str = "") -> None:
        self.show_message(failure.message, failure.details, heading)

    def show_message(self, message: str, details: str = "", heading: str = "") -> None:
        self.heading_label.setText(heading)
        self.heading_label.setVisible(bool(heading))
        self.message_label.setText(message)
        self.details_text.setPlainText(details)
        self.details_button.setChecked(False)
        self.details_button.setVisible(bool(details))
        self.setVisible(True)

    def clear(self) -> None:
        self.setVisible(False)
        self.heading_label.clear()
        self.message_label.clear()
        self.details_text.clear()
        self.details_button.setChecked(False)

    def _on_details_toggled(self, shown: bool) -> None:
        self.details_text.setVisible(shown)
        self.details_button.setArrowType(
            Qt.ArrowType.DownArrow if shown else Qt.ArrowType.RightArrow
        )
