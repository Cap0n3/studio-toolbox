"""The extraction tool's page: one URL in, one audio file out."""

from __future__ import annotations

import os
import shutil
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

from PySide6.QtCore import QProcess
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from studio_toolbox.app.context import AppContext
from studio_toolbox.app.formatting import format_duration
from studio_toolbox.app.widgets.failure_view import FailureView
from studio_toolbox.app.widgets.folder_field import FolderField
from studio_toolbox.app.widgets.format_quality_picker import FormatQualityPicker
from studio_toolbox.core.binaries import Binary, child_environment
from studio_toolbox.core.jobs import (
    ItemFinished,
    ItemInfo,
    ItemOutcome,
    ItemStatus,
    JobEvent,
    JobOutcome,
    Progress,
    Stage,
    StageChanged,
)
from studio_toolbox.core.outputs import check_destination
from studio_toolbox.core.ytdlp import version_age_days
from studio_toolbox.runtime.job_runner import JobHandle
from studio_toolbox.tools.extract.pipeline import ExtractRequest, extract_audio
from studio_toolbox.tools.extract.prefs import ExtractPrefs

TOOL_ID = "extract"
REQUIRED_BINARIES = frozenset({Binary.YTDLP, Binary.FFMPEG})

YTDLP_OLD_AFTER_DAYS = 90
_BAR_STEPS = 1000
_STAGE_TEXT = {
    Stage.LOOKUP: "Looking up the video",
    Stage.DOWNLOAD: "Downloading",
    Stage.CONVERT: "Converting",
}


def looks_like_url(text: str) -> bool:
    """Whether `text` is plausibly an http(s) address. yt-dlp decides the rest."""
    text = text.strip()
    if not text or any(character.isspace() for character in text):
        return False
    try:
        parts = urlsplit(text)
    except ValueError:
        return False
    return parts.scheme.lower() in ("http", "https") and "." in parts.netloc.strip(".")


def ytdlp_age_notice(version: str | None, today: date) -> str:
    """A line advising an update when the installed yt-dlp is old; "" otherwise."""
    age = version_age_days(version, today)
    if age is None or age <= YTDLP_OLD_AFTER_DAYS:
        return ""
    return (
        f"Your yt-dlp is {age} days old. Sites change often, so downloads may fail "
        "until it is updated:  brew upgrade yt-dlp"
    )


class ExtractView(QWidget):
    def __init__(self, context: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._context = context
        self._store = context.settings_for(TOOL_ID)
        self._prefs, notes = ExtractPrefs.from_mapping(self._store.read())
        self._handle: JobHandle | None = None
        self._item_outcome: ItemOutcome | None = None
        self._stage: Stage | None = None
        self._output: Path | None = None

        self._build_widgets()
        self.picker.set_state(self._prefs.format_id, self._prefs.qualities)
        self.folder_field.set_folder(self._prefs.folder)
        if notes:
            self.message_view.show_message("\n".join(notes))

        context.jobs.busy_changed.connect(self._update_controls)
        context.binaries.changed.connect(self._on_binaries_changed)
        self._update_age_notice()
        self._update_controls()

    # -- construction --------------------------------------------------------------

    def _build_widgets(self) -> None:
        self.url_edit = QLineEdit()
        self.url_edit.setPlaceholderText("https://…  the address of one video")
        self.url_edit.setClearButtonEnabled(True)
        self.url_edit.textChanged.connect(self._update_controls)
        self.url_edit.returnPressed.connect(self.start)
        self.paste_button = QPushButton("Paste")
        self.paste_button.clicked.connect(self.paste)
        url_row = QHBoxLayout()
        url_row.addWidget(QLabel("Video URL:"))
        url_row.addWidget(self.url_edit, 1)
        url_row.addWidget(self.paste_button)

        self.picker = FormatQualityPicker(pcm_options=False)
        self.picker.changed.connect(self._on_choices_changed)
        self.quality_note = QLabel(
            "The best audio the site offers is used. Online audio is already compressed, "
            "so WAV, FLAC and AIFF give a bigger file, not better sound."
        )
        self.quality_note.setWordWrap(True)
        self.quality_note.setEnabled(False)  # the platform's secondary text colour
        format_box = QGroupBox("Output format")
        format_layout = QVBoxLayout(format_box)
        format_layout.addWidget(self.picker)
        format_layout.addWidget(self.quality_note)
        format_layout.addStretch(1)

        self.folder_field = FolderField()
        self.folder_field.changed.connect(self._on_choices_changed)
        folder_box = QGroupBox("Save to")
        folder_layout = QVBoxLayout(folder_box)
        folder_layout.addWidget(self.folder_field)
        folder_layout.addStretch(1)

        options = QHBoxLayout()
        options.setSpacing(16)
        options.addWidget(format_box, 1)
        options.addWidget(folder_box, 1)

        self.age_notice = QLabel()
        self.age_notice.setWordWrap(True)
        self.age_notice.setVisible(False)

        self.title_label = QLabel()
        title_font = self.title_label.font()
        title_font.setBold(True)
        self.title_label.setFont(title_font)
        self.title_label.setWordWrap(True)
        self.status_label = QLabel()
        self.status_label.setWordWrap(True)
        self.progress_bar = QProgressBar()
        self.progress_bar.setTextVisible(False)
        self.reveal_button = QPushButton("Show in Finder")
        self.reveal_button.clicked.connect(self.reveal_output)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.clicked.connect(self.cancel)
        self.start_button = QPushButton("Extract Audio")
        self.start_button.setDefault(True)
        self.start_button.clicked.connect(self.start)

        action_row = QHBoxLayout()
        action_row.addWidget(self.status_label, 1)
        action_row.addWidget(self.progress_bar, 1)
        action_row.addWidget(self.reveal_button)
        action_row.addWidget(self.cancel_button)
        action_row.addWidget(self.start_button)

        self.message_view = FailureView()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        layout.addLayout(url_row)
        layout.addLayout(options)
        layout.addWidget(self.age_notice)
        layout.addWidget(self.title_label)
        layout.addLayout(action_row)
        layout.addWidget(self.message_view)
        layout.addStretch(1)

    # -- choices ---------------------------------------------------------------------

    def paste(self) -> None:
        """Put the clipboard's text into the URL field."""
        text = QGuiApplication.clipboard().text().strip()
        if text:
            self.url_edit.setText(text)
        self.url_edit.setFocus()

    def _on_choices_changed(self) -> None:
        folder = self.folder_field.folder() or self._prefs.folder
        self._prefs = self._prefs.with_changes(
            format_id=self.picker.format().id, qualities=self._lossy_qualities(), folder=folder
        )
        self._store.write(self._prefs.to_mapping())
        self._update_controls()

    def _lossy_qualities(self) -> dict:
        chosen = self.picker.qualities()
        return {format_id: chosen[format_id] for format_id in self._prefs.qualities}

    # -- yt-dlp age notice (self-contained; remove with ytdlp_age_notice) -----------------

    def _update_age_notice(self) -> None:
        version = self._context.binaries.status(Binary.YTDLP).version
        text = ytdlp_age_notice(version, date.today())
        self.age_notice.setText(text)
        self.age_notice.setVisible(bool(text))

    def _on_binaries_changed(self) -> None:
        self._update_age_notice()
        self._update_controls()

    # -- running -------------------------------------------------------------------

    @property
    def is_running(self) -> bool:
        return self._handle is not None

    def _can_start(self) -> bool:
        return (
            not self.is_running
            and looks_like_url(self.url_edit.text())
            and not self._context.jobs.is_busy
            and not self._context.binaries.missing(REQUIRED_BINARIES)
        )

    def start(self) -> None:
        binaries = self._context.binaries
        binaries.refresh_paths()  # the banner appears by itself if something has gone
        if not self._can_start():
            self._update_controls()
            return
        prefs = self._prefs
        problem = check_destination(prefs.folder)
        if problem is not None:
            self.message_view.show_failure(problem, heading="The extraction was not started")
            return
        ffmpeg = binaries.status(Binary.FFMPEG).path
        if ffmpeg is None:
            return
        deno = self._find_deno()
        request = ExtractRequest(
            url=self.url_edit.text().strip(),
            format=prefs.format,
            quality=prefs.quality,
            output_folder=prefs.folder,
            ffmpeg_dir=ffmpeg.parent,
            details_header=self._details_header(deno),
            deno_found=deno is not None,
        )
        self.message_view.clear()
        self.title_label.clear()
        self._item_outcome = None
        self._stage = None
        self._output = None
        self._handle = self._context.jobs.start(self._make_pipeline(request))
        self._handle.event.connect(self._on_event)
        self._handle.finished.connect(self._on_finished)
        self.status_label.setText("Starting…")
        self._show_progress(None)
        self._update_controls()

    def _make_pipeline(self, request: ExtractRequest):
        return extract_audio(request)

    @staticmethod
    def _find_deno() -> Path | None:
        """Where yt-dlp will find deno, looking where its process will look."""
        found = shutil.which("deno", path=child_environment(os.environ)["PATH"])
        return Path(found) if found else None

    def _details_header(self, deno: Path | None) -> str:
        binaries = self._context.binaries
        ytdlp = binaries.status(Binary.YTDLP)
        ffmpeg = binaries.status(Binary.FFMPEG)
        return "\n".join(
            [
                f"yt-dlp {ytdlp.version or '(version unknown)'} at {ytdlp.path}",
                f"{ffmpeg.version or 'ffmpeg (version unknown)'} at {ffmpeg.path}",
                f"deno: {deno}" if deno is not None else "deno: not found",
            ]
        )

    def cancel(self) -> None:
        if self.is_running:
            self.cancel_button.setEnabled(False)
            self.status_label.setText("Cancelling…")
            self._context.jobs.cancel()

    def _on_event(self, event: JobEvent) -> None:
        if isinstance(event, StageChanged):
            self._stage = event.stage
            self.status_label.setText(f"{_STAGE_TEXT[event.stage]}…")
        elif isinstance(event, ItemInfo):
            self.title_label.setText(f"{event.title}  ·  {format_duration(event.duration_s)}")
        elif isinstance(event, Progress):
            self._show_progress(event.fraction)
            if self._stage in (Stage.DOWNLOAD, Stage.CONVERT):
                text = _STAGE_TEXT[self._stage]
                # An unknown size or duration gives no percentage rather than a wrong one.
                self.status_label.setText(
                    f"{text}…" if event.fraction is None else f"{text} {event.fraction:.0%}"
                )
        elif isinstance(event, ItemFinished):
            self._item_outcome = event.outcome

    def _on_finished(self, outcome: JobOutcome) -> None:
        self._handle = None
        item = self._item_outcome
        succeeded = False
        if outcome.failure is not None:
            # The pipeline itself broke.
            self.status_label.setText("Stopped")
            self.message_view.show_failure(outcome.failure, heading="The extraction stopped")
        elif outcome.cancelled:
            self.status_label.setText("Cancelled")
        elif item is not None and item.status is ItemStatus.DONE and item.output_path is not None:
            succeeded = True
            self._output = item.output_path
            self.status_label.setText(f"Saved: {item.output_path.name}")
            self.status_label.setToolTip(str(item.output_path))
        else:
            self.status_label.setText("Failed")
            if item is not None and item.failure is not None:
                self.message_view.show_failure(item.failure, heading="The audio was not extracted")
        self._update_controls()
        # Ready for the next URL without a click: a finished one is cleared, a
        # failed or cancelled one stays, selected, so pasting replaces it.
        if succeeded:
            self.url_edit.clear()
        self.url_edit.setFocus()
        self.url_edit.selectAll()

    def reveal_output(self) -> None:
        path = self._output
        if path is None:
            return
        if not path.exists():
            # Moved, renamed or deleted since it was saved: say so, and withdraw
            # the button, since there is nothing left to show.
            self._output = None
            self.status_label.setText("File no longer there")
            self.message_view.show_message(
                f"“{path.name}” is no longer in {path.parent}. "
                "It was moved, renamed or deleted after it was saved.",
                heading="The file can't be shown",
            )
            self._update_controls()
            return
        self._reveal(path)

    def _reveal(self, path: Path) -> None:
        QProcess.startDetached("/usr/bin/open", ["-R", str(path)])

    # -- display -----------------------------------------------------------------

    def _show_progress(self, fraction: float | None) -> None:
        if fraction is None:
            self.progress_bar.setRange(0, 0)  # indeterminate
        else:
            self.progress_bar.setRange(0, _BAR_STEPS)
            self.progress_bar.setValue(int(fraction * _BAR_STEPS))

    def _update_controls(self, *_: object) -> None:
        running = self.is_running
        self.url_edit.setEnabled(not running)
        self.paste_button.setEnabled(not running)
        self.picker.setEnabled(not running)
        self.folder_field.setEnabled(not running)
        self.start_button.setEnabled(self._can_start())
        self.cancel_button.setVisible(running)
        if not running:
            self.cancel_button.setEnabled(True)
        self.progress_bar.setVisible(running)
        self.reveal_button.setVisible(not running and self._output is not None)
