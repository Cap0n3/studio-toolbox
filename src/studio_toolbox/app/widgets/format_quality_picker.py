"""Output format and the quality controls that apply to it."""

from __future__ import annotations

from collections.abc import Mapping

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QComboBox, QFormLayout, QWidget

from studio_toolbox.core.formats import (
    BIT_DEPTHS,
    DEFAULT_FORMAT,
    FORMATS,
    SAMPLE_RATES,
    OutputFormat,
    Quality,
    QualityKind,
    format_by_id,
)

_SAME_AS_SOURCE = 0  # combo box data standing for Quality's None


def _sample_rate_label(rate: int) -> str:
    return f"{rate / 1000:g} kHz"


class FormatQualityPicker(QWidget):
    """Built from the format table, so a new format needs no change here.

    Each format keeps its own quality while the user switches between formats.
    With `pcm_options=False` the lossless formats show no quality controls.
    """

    changed = Signal()  # the user changed the format or a quality setting

    def __init__(self, pcm_options: bool = True, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._pcm_options = pcm_options
        self._qualities: dict[str, Quality] = {}
        self._loading = False

        self.format_combo = QComboBox()
        for fmt in FORMATS:
            self.format_combo.addItem(fmt.label, fmt.id)
        self.bitrate_combo = QComboBox()
        self.sample_rate_combo = QComboBox()
        self.sample_rate_combo.addItem("Same as source", _SAME_AS_SOURCE)
        for rate in SAMPLE_RATES:
            self.sample_rate_combo.addItem(_sample_rate_label(rate), rate)
        self.bit_depth_combo = QComboBox()
        self.bit_depth_combo.addItem("Same as source", _SAME_AS_SOURCE)
        for depth in BIT_DEPTHS:
            self.bit_depth_combo.addItem(f"{depth}-bit", depth)

        self._form = QFormLayout(self)
        self._form.setContentsMargins(0, 0, 0, 0)
        self._form.addRow("Format:", self.format_combo)
        self._form.addRow("Bitrate:", self.bitrate_combo)
        self._form.addRow("Sample rate:", self.sample_rate_combo)
        self._form.addRow("Bit depth:", self.bit_depth_combo)

        self.format_combo.currentIndexChanged.connect(self._on_format_changed)
        self.bitrate_combo.currentIndexChanged.connect(self._on_quality_changed)
        self.sample_rate_combo.currentIndexChanged.connect(self._on_quality_changed)
        self.bit_depth_combo.currentIndexChanged.connect(self._on_quality_changed)
        self.set_state(DEFAULT_FORMAT.id, {})

    def format(self) -> OutputFormat:
        return format_by_id(self.format_combo.currentData()) or DEFAULT_FORMAT

    def quality(self) -> Quality:
        return self._quality_of(self.format())

    def qualities(self) -> dict[str, Quality]:
        """The quality of every format, by format id."""
        return {fmt.id: self._quality_of(fmt) for fmt in FORMATS}

    def set_state(self, format_id: str, qualities: Mapping[str, Quality]) -> None:
        """Show the given choices without emitting `changed`."""
        self._qualities = dict(qualities)
        self._loading = True
        try:
            index = self.format_combo.findData(format_id)
            self.format_combo.setCurrentIndex(index if index >= 0 else 0)
            self._show_quality_of_current_format()
        finally:
            self._loading = False

    def _quality_of(self, fmt: OutputFormat) -> Quality:
        stored = self._qualities.get(fmt.id)
        if fmt.quality_kind is QualityKind.BITRATE:
            if stored is not None and stored.bitrate_kbps in fmt.bitrates:
                return Quality(bitrate_kbps=stored.bitrate_kbps)
            return Quality(bitrate_kbps=fmt.default_bitrate)
        if stored is None or not self._pcm_options:
            return Quality()
        return Quality(sample_rate=stored.sample_rate, bit_depth=stored.bit_depth)

    def _show_quality_of_current_format(self) -> None:
        fmt = self.format()
        quality = self._quality_of(fmt)
        was_loading, self._loading = self._loading, True
        try:
            self.bitrate_combo.clear()
            for bitrate in fmt.bitrates:
                self.bitrate_combo.addItem(f"{bitrate} kbps", bitrate)
            self._select(self.bitrate_combo, quality.bitrate_kbps)
            self._select(self.sample_rate_combo, quality.sample_rate or _SAME_AS_SOURCE)
            self._select(self.bit_depth_combo, quality.bit_depth or _SAME_AS_SOURCE)
        finally:
            self._loading = was_loading
        lossy = fmt.quality_kind is QualityKind.BITRATE
        pcm = fmt.quality_kind is QualityKind.PCM and self._pcm_options
        self._form.setRowVisible(self.bitrate_combo, lossy)
        self._form.setRowVisible(self.sample_rate_combo, pcm)
        self._form.setRowVisible(self.bit_depth_combo, pcm)

    @staticmethod
    def _select(combo: QComboBox, data: int | None) -> None:
        index = combo.findData(data)
        combo.setCurrentIndex(index if index >= 0 else 0)

    def _on_format_changed(self) -> None:
        if self._loading:
            return
        self._show_quality_of_current_format()
        self.changed.emit()

    def _on_quality_changed(self) -> None:
        if self._loading:
            return
        fmt = self.format()
        if fmt.quality_kind is QualityKind.BITRATE:
            self._qualities[fmt.id] = Quality(bitrate_kbps=self.bitrate_combo.currentData())
        else:
            self._qualities[fmt.id] = Quality(
                sample_rate=self.sample_rate_combo.currentData() or None,
                bit_depth=self.bit_depth_combo.currentData() or None,
            )
        self.changed.emit()
