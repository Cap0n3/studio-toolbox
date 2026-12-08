"""What a tool tells the shell about itself."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtWidgets import QWidget

from studio_toolbox.app.context import AppContext
from studio_toolbox.core.binaries import Binary


@dataclass(frozen=True)
class ToolDefinition:
    id: str  # stable; also the name of the tool's settings group
    title: str  # sidebar label
    icon: str | None
    required_binaries: frozenset[Binary]
    create_view: Callable[[AppContext], QWidget]
