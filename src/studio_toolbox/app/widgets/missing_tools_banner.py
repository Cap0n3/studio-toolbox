"""Tells the user which required tools are missing and how to install them."""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QWidget

from studio_toolbox.core.binaries import Binary
from studio_toolbox.runtime.binary_service import BinaryService


def _join(names: Sequence[str]) -> str:
    if len(names) <= 2:
        return " and ".join(names)
    return ", ".join(names[:-1]) + " and " + names[-1]


def missing_tools_text(missing: Sequence[Binary]) -> str:
    """Name the missing tools and the exact command that installs each."""
    by_formula: dict[str, list[str]] = {}
    for binary in missing:
        by_formula.setdefault(binary.formula, []).append(binary.executable)
    lines = []
    for formula, names in by_formula.items():
        verb = "is" if len(names) == 1 else "are"
        lines.append(f"{_join(names)} {verb} not installed. Install with:  brew install {formula}")
    return "\n".join(lines)


class MissingToolsBanner(QFrame):
    """Visible only while one of `required` is missing. Written once, used by every tool page."""

    def __init__(
        self,
        binaries: BinaryService,
        required: Iterable[Binary],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._binaries = binaries
        # Enum order, so the text does not depend on set ordering.
        self._required = [binary for binary in Binary if binary in set(required)]
        self.setFrameShape(QFrame.Shape.StyledPanel)

        self.label = QLabel()
        self.label.setWordWrap(True)
        self.label.setTextFormat(Qt.TextFormat.PlainText)
        self.label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.check_button = QPushButton("Check Again")
        self.check_button.clicked.connect(self._check_again)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.addWidget(self.label, 1)
        layout.addWidget(self.check_button, 0, Qt.AlignmentFlag.AlignTop)

        binaries.changed.connect(self._update)
        self._update()

    def _check_again(self) -> None:
        self._binaries.refresh()

    def _update(self) -> None:
        missing = self._binaries.missing(self._required)
        self.label.setText(missing_tools_text(missing))
        self.setVisible(bool(missing))
