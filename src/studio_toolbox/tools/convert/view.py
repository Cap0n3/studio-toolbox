"""The conversion tool's page: file list, output choices, progress."""

from __future__ import annotations

import os
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from PySide6.QtCore import QCoreApplication, Qt
from PySide6.QtGui import QDragEnterEvent, QDropEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from studio_toolbox.app.context import AppContext
from studio_toolbox.app.formatting import format_duration
from studio_toolbox.app.widgets.failure_view import FailureView
from studio_toolbox.app.widgets.folder_field import FolderField
from studio_toolbox.app.widgets.format_quality_picker import FormatQualityPicker
from studio_toolbox.core.binaries import Binary
from studio_toolbox.core.failures import Failure
from studio_toolbox.core.jobs import (
    ItemFinished,
    ItemStarted,
    ItemStatus,
    JobEvent,
    JobOutcome,
    Progress,
)
from studio_toolbox.core.media import MediaInfo
from studio_toolbox.core.outputs import check_destination
from studio_toolbox.runtime.job_runner import JobHandle
from studio_toolbox.runtime.probe_queue import ProbeQueue, ProbeResult
from studio_toolbox.tools.convert.pipeline import (
    ConvertItem,
    ConvertRequest,
    convert_batch,
    destination_folder,
)
from studio_toolbox.tools.convert.prefs import ConvertPrefs, LocationMode

TOOL_ID = "convert"
REQUIRED_BINARIES = frozenset({Binary.FFMPEG, Binary.FFPROBE})

_COLUMN_NAME, _COLUMN_DURATION, _COLUMN_FORMAT, _COLUMN_STATUS = range(4)
_SKIPPED_NAMES_SHOWN = 5
_BAR_STEPS_PER_FILE = 100


class RowState(Enum):
    READY = "Ready"
    WAITING = "Waiting"
    CONVERTING = "Converting"
    DONE = "Done"
    FAILED = "Failed"
    CANCELLED = "Cancelled"
    NOT_CONVERTED = "Not converted"  # the batch stopped before this file


@dataclass
class _Row:
    path: Path
    media: MediaInfo
    item: QTreeWidgetItem
    state: RowState = RowState.READY
    fraction: float | None = None
    failure: Failure | None = None
    output: Path | None = None


def source_format_label(path: Path, media: MediaInfo) -> str:
    """The format as the user knows it: the file's extension, else ffprobe's name."""
    name = path.suffix.lstrip(".") or media.format_name.split(",")[0] or media.codec
    return name.upper()


def expand_folders(paths: Iterable[Path]) -> list[Path]:
    """Replace each folder by the visible files directly inside it (no subfolders)."""
    files: list[Path] = []
    for path in paths:
        if path.is_dir():
            try:
                children = sorted(path.iterdir(), key=lambda child: child.name.lower())
            except OSError:
                continue
            files += [c for c in children if c.is_file() and not c.name.startswith(".")]
        else:
            files.append(path)
    return files


def skipped_message(skipped: Sequence[ProbeResult]) -> tuple[str, str]:
    """One message for all rejected files: (summary, full list with reasons)."""
    described = [f"{result.path.name}: {result.reason}" for result in skipped]
    count = len(skipped)
    noun = "file was" if count == 1 else "files were"
    summary = f"{count} {noun} not added.\n" + "\n".join(described[:_SKIPPED_NAMES_SHOWN])
    if count > _SKIPPED_NAMES_SHOWN:
        summary += f"\n… and {count - _SKIPPED_NAMES_SHOWN} more (see Details)."
        return summary, "\n".join(f"{result.path}: {result.reason}" for result in skipped)
    return summary, ""


def batch_summary(rows: Sequence[_Row]) -> str:
    """For example "7 converted, 1 failed"."""
    parts = []
    for state, word in (
        (RowState.DONE, "converted"),
        (RowState.FAILED, "failed"),
        (RowState.CANCELLED, "cancelled"),
        (RowState.NOT_CONVERTED, "not converted"),
    ):
        count = sum(row.state is state for row in rows)
        if count or state is RowState.DONE:
            parts.append(f"{count} {word}")
    return ", ".join(parts)


class ConvertView(QWidget):
    def __init__(self, context: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._context = context
        self._store = context.settings_for(TOOL_ID)
        self._prefs, notes = ConvertPrefs.from_mapping(self._store.read())
        self._rows: list[_Row] = []
        self._handle: JobHandle | None = None
        self._finished_in_job = 0
        self._probes = ProbeQueue(context.binaries, parent=self)
        self.setAcceptDrops(True)

        self._build_widgets()
        self._show_prefs()
        if notes:
            self.message_view.show_message("\n".join(notes))

        self._probes.progress.connect(self._on_probe_progress)
        self._probes.batch_finished.connect(self._on_probed)
        context.jobs.busy_changed.connect(self._update_controls)
        context.binaries.changed.connect(self._update_controls)
        app = QCoreApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self._probes.shutdown)
        self._update_controls()

    # -- construction --------------------------------------------------------------

    def _build_widgets(self) -> None:
        self.add_button = QPushButton("Add Files…")
        self.remove_button = QPushButton("Remove")
        self.clear_button = QPushButton("Clear")
        self.list_hint = QLabel("Drop audio files or folders here, or click Add Files…")
        self.list_hint.setEnabled(False)  # the platform's secondary text colour
        self.add_button.clicked.connect(self.choose_files)
        self.remove_button.clicked.connect(self.remove_selected)
        self.clear_button.clicked.connect(self.clear)

        toolbar = QHBoxLayout()
        toolbar.addWidget(self.add_button)
        toolbar.addWidget(self.remove_button)
        toolbar.addWidget(self.clear_button)
        toolbar.addSpacing(12)
        toolbar.addWidget(self.list_hint)
        toolbar.addStretch(1)

        self.file_list = QTreeWidget()
        self.file_list.setHeaderLabels(["File", "Duration", "Format", "Status"])
        self.file_list.setRootIsDecorated(False)
        self.file_list.setUniformRowHeights(True)
        self.file_list.setAlternatingRowColors(True)
        self.file_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        header = self.file_list.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(_COLUMN_NAME, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(_COLUMN_DURATION, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(_COLUMN_FORMAT, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(_COLUMN_STATUS, QHeaderView.ResizeMode.Interactive)
        header.resizeSection(_COLUMN_STATUS, 260)
        self.file_list.itemSelectionChanged.connect(self._on_selection_changed)
        for key in (QKeySequence.StandardKey.Delete, QKeySequence(Qt.Key.Key_Backspace)):
            shortcut = QShortcut(key, self.file_list)
            shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
            shortcut.activated.connect(self.remove_selected)

        self.message_view = FailureView()

        self.picker = FormatQualityPicker()
        self.picker.changed.connect(self._on_choices_changed)
        format_box = QGroupBox("Output format")
        format_layout = QVBoxLayout(format_box)
        format_layout.addWidget(self.picker)
        format_layout.addStretch(1)

        self.source_folder_radio = QRadioButton("Same folder as each source file")
        self.chosen_folder_radio = QRadioButton("A folder I choose:")
        self._location_group = QButtonGroup(self)
        self._location_group.addButton(self.source_folder_radio)
        self._location_group.addButton(self.chosen_folder_radio)
        self._location_group.buttonToggled.connect(self._on_location_toggled)
        self.folder_field = FolderField()
        self.folder_field.changed.connect(self._on_choices_changed)
        location_box = QGroupBox("Save to")
        location_layout = QVBoxLayout(location_box)
        location_layout.addWidget(self.source_folder_radio)
        location_layout.addWidget(self.chosen_folder_radio)
        location_layout.addWidget(self.folder_field)
        location_layout.addStretch(1)

        options = QHBoxLayout()
        options.setSpacing(16)
        options.addWidget(format_box, 1)
        options.addWidget(location_box, 1)

        self.status_label = QLabel()
        self.overall_bar = QProgressBar()
        self.overall_bar.setTextVisible(False)
        self.cancel_button = QPushButton("Cancel")
        self.start_button = QPushButton("Convert")
        self.start_button.setDefault(True)
        self.cancel_button.clicked.connect(self.cancel)
        self.start_button.clicked.connect(self.start)

        bottom = QHBoxLayout()
        bottom.addWidget(self.status_label, 1)
        bottom.addWidget(self.overall_bar, 1)
        bottom.addWidget(self.cancel_button)
        bottom.addWidget(self.start_button)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        layout.addLayout(toolbar)
        layout.addWidget(self.file_list, 1)
        layout.addWidget(self.message_view)
        layout.addLayout(options)
        layout.addLayout(bottom)

    # -- preferences -----------------------------------------------------------------

    def _show_prefs(self) -> None:
        prefs = self._prefs
        self.picker.set_state(prefs.format_id, prefs.qualities)
        self.folder_field.set_folder(prefs.folder)
        chosen = prefs.location_mode is LocationMode.CHOSEN_FOLDER
        blocked = self._location_group.blockSignals(True)
        self.chosen_folder_radio.setChecked(chosen)
        self.source_folder_radio.setChecked(not chosen)
        self._location_group.blockSignals(blocked)

    def _on_location_toggled(self, _button: QRadioButton, checked: bool) -> None:
        if checked:  # one notification per change, not one per button
            self._on_choices_changed()

    def _on_choices_changed(self) -> None:
        """A format, quality or location control was changed by the user."""
        mode = (
            LocationMode.CHOSEN_FOLDER
            if self.chosen_folder_radio.isChecked()
            else LocationMode.SOURCE_FOLDER
        )
        self._prefs = self._prefs.with_changes(
            format_id=self.picker.format().id,
            qualities=self.picker.qualities(),
            location_mode=mode,
            folder=self.folder_field.folder(),
        )
        self._store.write(self._prefs.to_mapping())
        self._update_controls()

    # -- adding and removing files ---------------------------------------------------

    @property
    def is_running(self) -> bool:
        return self._handle is not None

    def _can_edit_list(self) -> bool:
        return not self.is_running and not self._probes.is_busy

    def choose_files(self) -> None:
        if not self._can_edit_list():
            return
        paths = self._pick_files()
        if paths:
            self._prefs = self._prefs.with_changes(picker_dir=paths[0].parent)
            self._store.write(self._prefs.to_mapping())
            self.add_paths(paths)

    def _pick_files(self) -> list[Path]:
        start = self._prefs.picker_dir or Path.home()
        names, _ = QFileDialog.getOpenFileNames(self, "Add Files", str(start))
        return [Path(name) for name in names]

    def add_paths(self, paths: Iterable[Path]) -> None:
        """Add files, and the files directly inside any folders, to the list.

        Each one is inspected first; `batch_finished` of the probe queue adds
        the accepted ones and reports the rest in one message.
        """
        if not self._can_edit_list():
            return
        listed = {row.path for row in self._rows}
        new: list[Path] = []
        for path in expand_folders(Path(os.path.abspath(p)) for p in paths):
            if path not in listed:
                listed.add(path)
                new.append(path)
        if not new:
            self.message_view.show_message("Those files are already in the list.")
            return
        self.message_view.clear()
        self._probes.probe(new)
        self._on_probe_progress(0, len(new))
        self._update_controls()

    def _on_probe_progress(self, done: int, total: int) -> None:
        self.status_label.setText(f"Reading {min(done + 1, total)} of {total}…")

    def _on_probed(self, results: list[ProbeResult]) -> None:
        for result in results:
            if result.media is not None:
                self._append_row(result.path, result.media)
        skipped = [result for result in results if result.media is None]
        if skipped:
            self.message_view.show_message(*skipped_message(skipped))
        self.status_label.clear()
        self._update_controls()

    def _append_row(self, path: Path, media: MediaInfo) -> None:
        item = QTreeWidgetItem(
            [path.name, format_duration(media.duration_s), source_format_label(path, media), ""]
        )
        item.setToolTip(_COLUMN_NAME, str(path))
        item.setTextAlignment(
            _COLUMN_DURATION, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        self.file_list.addTopLevelItem(item)
        self._rows.append(_Row(path, media, item))

    def remove_selected(self) -> None:
        if not self._can_edit_list():
            return
        selected = {id(item) for item in self.file_list.selectedItems()}
        for row in [row for row in self._rows if id(row.item) in selected]:
            self._remove_row(row)
        self._update_controls()

    def clear(self) -> None:
        if not self._can_edit_list():
            return
        for row in list(self._rows):
            self._remove_row(row)
        self.message_view.clear()
        self.status_label.clear()
        self._update_controls()

    def _remove_row(self, row: _Row) -> None:
        self._rows.remove(row)
        self.file_list.takeTopLevelItem(self.file_list.indexOfTopLevelItem(row.item))

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if self._can_edit_list() and any(url.isLocalFile() for url in event.mimeData().urls()):
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        paths = [Path(url.toLocalFile()) for url in event.mimeData().urls() if url.isLocalFile()]
        if paths:
            event.acceptProposedAction()
            self.add_paths(paths)

    # -- running -------------------------------------------------------------------

    def _can_start(self) -> bool:
        return (
            bool(self._rows)
            and self._can_edit_list()
            and not self._context.jobs.is_busy
            and not self._context.binaries.missing(REQUIRED_BINARIES)
        )

    def start(self) -> None:
        """Convert every file in the list with the current choices."""
        binaries = self._context.binaries
        binaries.refresh_paths()  # the banner appears by itself if something has gone
        if not self._can_start():
            self._update_controls()
            return
        prefs = self._prefs
        if prefs.location_mode is LocationMode.CHOSEN_FOLDER and prefs.folder is None:
            self.message_view.show_message(
                "Choose an output folder first, or select “Same folder as each source file”."
            )
            return
        items = tuple(ConvertItem(row.path, row.media) for row in self._rows)
        for folder in dict.fromkeys(destination_folder(i, prefs.output_folder) for i in items):
            problem = check_destination(folder)
            if problem is not None:
                self.message_view.show_failure(problem, heading="The conversion was not started")
                return

        self.message_view.clear()
        for row in self._rows:
            row.state, row.fraction, row.failure, row.output = RowState.WAITING, None, None, None
            self._show_row(row)
        self._finished_in_job = 0
        request = ConvertRequest(
            items=items,
            format=prefs.format,
            quality=prefs.quality,
            output_folder=prefs.output_folder,
            ffmpeg_version=binaries.status(Binary.FFMPEG).version,
        )
        self._handle = self._context.jobs.start(convert_batch(request))
        self._handle.event.connect(self._on_event)
        self._handle.finished.connect(self._on_finished)
        self._show_overall_progress()
        self._update_controls()

    def cancel(self) -> None:
        if self.is_running:
            self.cancel_button.setEnabled(False)
            self.status_label.setText("Cancelling…")
            self._context.jobs.cancel()

    def _on_event(self, event: JobEvent) -> None:
        if not 0 <= event.item < len(self._rows):
            return
        row = self._rows[event.item]
        if isinstance(event, ItemStarted):
            row.state, row.fraction = RowState.CONVERTING, None
        elif isinstance(event, Progress):
            row.fraction = event.fraction
        elif isinstance(event, ItemFinished):
            row.fraction = None
            if event.outcome.status is ItemStatus.DONE:
                row.state, row.output = RowState.DONE, event.outcome.output_path
            else:
                row.state, row.failure = RowState.FAILED, event.outcome.failure
            self._finished_in_job += 1
        else:
            return
        self._show_row(row)
        self.file_list.scrollToItem(row.item)
        self._show_overall_progress()

    def _on_finished(self, outcome: JobOutcome) -> None:
        self._handle = None
        leftover = RowState.CANCELLED if outcome.cancelled else RowState.NOT_CONVERTED
        for row in self._rows:
            if row.state in (RowState.WAITING, RowState.CONVERTING):
                row.state, row.fraction = leftover, None
                self._show_row(row)
        self.status_label.setText(batch_summary(self._rows))
        self.overall_bar.setValue(0)

        first_failed = next((row for row in self._rows if row.failure is not None), None)
        if outcome.failure is not None:
            # The pipeline itself broke; that outranks any single file's failure.
            self.message_view.show_failure(outcome.failure, heading="The conversion stopped")
        elif first_failed is not None:
            self.file_list.setCurrentItem(first_failed.item)
            self._show_row_failure(first_failed)
        self._update_controls()

    # -- display -----------------------------------------------------------------

    def _show_row(self, row: _Row) -> None:
        text = "" if row.state is RowState.READY else row.state.value
        tooltip = ""
        if row.state is RowState.CONVERTING:
            # An unknown duration gives no percentage rather than a wrong one.
            text = "Converting…" if row.fraction is None else f"Converting {row.fraction:.0%}"
        elif row.state is RowState.DONE and row.output is not None:
            text = f"Done: {row.output.name}"
            tooltip = str(row.output)
        elif row.state is RowState.FAILED and row.failure is not None:
            tooltip = row.failure.message
        row.item.setText(_COLUMN_STATUS, text)
        row.item.setToolTip(_COLUMN_STATUS, tooltip)

    def _show_overall_progress(self) -> None:
        total = len(self._rows)
        current = next((r for r in self._rows if r.state is RowState.CONVERTING), None)
        partial = (current.fraction or 0.0) if current is not None else 0.0
        self.overall_bar.setRange(0, total * _BAR_STEPS_PER_FILE)
        self.overall_bar.setValue(int((self._finished_in_job + partial) * _BAR_STEPS_PER_FILE))
        number = min(self._finished_in_job + 1, total)
        self.status_label.setText(f"{number} of {total} files")

    def _on_selection_changed(self) -> None:
        selected = self.file_list.selectedItems()
        if len(selected) == 1 and not self.is_running:
            row = next((row for row in self._rows if row.item is selected[0]), None)
            if row is not None and row.failure is not None:
                self._show_row_failure(row)
        self._update_controls()

    def _show_row_failure(self, row: _Row) -> None:
        if row.failure is not None:
            self.message_view.show_failure(row.failure, heading=f"{row.path.name} was not converted")

    def _update_controls(self, *_: object) -> None:
        running = self.is_running
        editable = self._can_edit_list()
        self.add_button.setEnabled(editable)
        self.remove_button.setEnabled(editable and bool(self.file_list.selectedItems()))
        self.clear_button.setEnabled(editable and bool(self._rows))
        self.list_hint.setVisible(not self._rows)
        self.picker.setEnabled(not running)
        self.source_folder_radio.setEnabled(not running)
        self.chosen_folder_radio.setEnabled(not running)
        self.folder_field.setEnabled(not running and self.chosen_folder_radio.isChecked())
        self.start_button.setEnabled(self._can_start())
        self.cancel_button.setVisible(running)
        if not running:
            self.cancel_button.setEnabled(True)
        self.overall_bar.setVisible(running)
