"""Remembered choices of the conversion tool, to and from a plain mapping. Qt-free."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from enum import Enum
from pathlib import Path

from studio_toolbox.core.formats import (
    BIT_DEPTHS,
    DEFAULT_FORMAT,
    FORMATS,
    SAMPLE_RATES,
    OutputFormat,
    Quality,
    QualityKind,
    default_quality,
    format_by_id,
)
from studio_toolbox.core.settings_values import coerce_int, existing_folder

_SAME_AS_SOURCE = 0  # stored in place of None: settings hold only strings and integers


class LocationMode(Enum):
    SOURCE_FOLDER = "source"
    CHOSEN_FOLDER = "chosen"


def _default_qualities() -> dict[str, Quality]:
    return {fmt.id: default_quality(fmt) for fmt in FORMATS}


@dataclass(frozen=True)
class ConvertPrefs:
    format_id: str = DEFAULT_FORMAT.id
    qualities: Mapping[str, Quality] = field(default_factory=_default_qualities)  # by format id
    location_mode: LocationMode = LocationMode.SOURCE_FOLDER
    folder: Path | None = None  # the chosen folder; kept while the mode is SOURCE_FOLDER
    picker_dir: Path | None = None  # where the file picker was last used

    @property
    def format(self) -> OutputFormat:
        return format_by_id(self.format_id) or DEFAULT_FORMAT

    @property
    def quality(self) -> Quality:
        """The quality for the selected format."""
        return self.qualities.get(self.format.id) or default_quality(self.format)

    @property
    def output_folder(self) -> Path | None:
        """Where results go; None means next to each source file."""
        return self.folder if self.location_mode is LocationMode.CHOSEN_FOLDER else None

    def with_changes(self, **changes: object) -> ConvertPrefs:
        return replace(self, **changes)

    def to_mapping(self) -> dict[str, str | int]:
        values: dict[str, str | int] = {
            "format": self.format_id,
            "location_mode": self.location_mode.value,
            "folder": str(self.folder) if self.folder is not None else "",
            "picker_dir": str(self.picker_dir) if self.picker_dir is not None else "",
        }
        for fmt in FORMATS:
            quality = self.qualities.get(fmt.id) or default_quality(fmt)
            prefix = f"quality/{fmt.id}"
            if fmt.quality_kind is QualityKind.BITRATE:
                values[f"{prefix}/bitrate"] = quality.bitrate_kbps or fmt.default_bitrate or 0
            else:
                values[f"{prefix}/sample_rate"] = quality.sample_rate or _SAME_AS_SOURCE
                values[f"{prefix}/bit_depth"] = quality.bit_depth or _SAME_AS_SOURCE
        return values

    @classmethod
    def from_mapping(cls, values: Mapping[str, object]) -> tuple[ConvertPrefs, tuple[str, ...]]:
        """Build preferences from stored values, tolerating anything.

        Missing keys take their defaults silently. A value that is present but
        unusable (unknown format, wrong type, a folder that has gone) is reset
        to its default, and a sentence saying so is returned for the user.
        """
        notes: list[str] = []

        fmt = DEFAULT_FORMAT
        if "format" in values:
            stored = values["format"]
            found = format_by_id(stored) if isinstance(stored, str) else None
            if found is None:
                notes.append(
                    f"The saved output format is no longer available. Using {fmt.label} instead."
                )
            else:
                fmt = found

        qualities = {each.id: _read_quality(each, values, notes) for each in FORMATS}

        mode = LocationMode.SOURCE_FOLDER
        if "location_mode" in values:
            try:
                mode = LocationMode(values["location_mode"])
            except ValueError:
                notes.append(
                    "The saved output location was not understood. "
                    "Using the same folder as each source file."
                )
        folder = existing_folder(values.get("folder"))
        if mode is LocationMode.CHOSEN_FOLDER and folder is None:
            mode = LocationMode.SOURCE_FOLDER
            stored_folder = values.get("folder")
            name = f" “{stored_folder}”" if isinstance(stored_folder, str) and stored_folder else ""
            notes.append(
                f"The saved output folder{name} no longer exists. "
                "Using the same folder as each source file."
            )

        prefs = cls(
            format_id=fmt.id,
            qualities=qualities,
            location_mode=mode,
            folder=folder,
            picker_dir=existing_folder(values.get("picker_dir")),
        )
        return prefs, tuple(notes)


def _read_quality(fmt: OutputFormat, values: Mapping[str, object], notes: list[str]) -> Quality:
    prefix = f"quality/{fmt.id}"

    def read(name: str, allowed: tuple[int, ...], default: int) -> int:
        key = f"{prefix}/{name}"
        if key not in values:
            return default
        number = coerce_int(values[key])
        if number not in allowed:
            notes.append(
                f"The saved {fmt.label} {name.replace('_', ' ')} was not valid "
                "and was reset to its default."
            )
            return default
        return number

    if fmt.quality_kind is QualityKind.BITRATE:
        return Quality(bitrate_kbps=read("bitrate", fmt.bitrates, fmt.default_bitrate or 0))
    sample_rate = read("sample_rate", (_SAME_AS_SOURCE, *SAMPLE_RATES), _SAME_AS_SOURCE)
    bit_depth = read("bit_depth", (_SAME_AS_SOURCE, *BIT_DEPTHS), _SAME_AS_SOURCE)
    return Quality(sample_rate=sample_rate or None, bit_depth=bit_depth or None)
