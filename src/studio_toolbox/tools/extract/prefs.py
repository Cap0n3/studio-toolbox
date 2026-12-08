"""Remembered choices of the extraction tool, to and from a plain mapping. Qt-free."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path

from studio_toolbox.core.formats import (
    DEFAULT_FORMAT,
    FORMATS,
    OutputFormat,
    Quality,
    QualityKind,
    default_quality,
    format_by_id,
)
from studio_toolbox.core.settings_values import coerce_int, existing_folder

_LOSSY_FORMATS = tuple(fmt for fmt in FORMATS if fmt.quality_kind is QualityKind.BITRATE)


def default_folder() -> Path:
    return Path.home() / "Downloads"


def _default_qualities() -> dict[str, Quality]:
    return {fmt.id: default_quality(fmt) for fmt in _LOSSY_FORMATS}


@dataclass(frozen=True)
class ExtractPrefs:
    format_id: str = DEFAULT_FORMAT.id
    # Bitrate per lossy format id; lossless formats have no quality choice here.
    qualities: Mapping[str, Quality] = field(default_factory=_default_qualities)
    folder: Path = field(default_factory=default_folder)

    @property
    def format(self) -> OutputFormat:
        return format_by_id(self.format_id) or DEFAULT_FORMAT

    @property
    def quality(self) -> Quality:
        """The quality for the selected format."""
        return self.qualities.get(self.format.id) or default_quality(self.format)

    def with_changes(self, **changes: object) -> ExtractPrefs:
        return replace(self, **changes)

    def to_mapping(self) -> dict[str, str | int]:
        values: dict[str, str | int] = {"format": self.format_id, "folder": str(self.folder)}
        for fmt in _LOSSY_FORMATS:
            quality = self.qualities.get(fmt.id) or default_quality(fmt)
            values[f"quality/{fmt.id}/bitrate"] = quality.bitrate_kbps or fmt.default_bitrate or 0
        return values

    @classmethod
    def from_mapping(cls, values: Mapping[str, object]) -> tuple[ExtractPrefs, tuple[str, ...]]:
        """Build preferences from stored values, tolerating anything.

        Missing keys take their defaults silently. A value that is present but
        unusable is reset to its default, and a sentence saying so is returned
        for the user.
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

        qualities: dict[str, Quality] = {}
        for lossy in _LOSSY_FORMATS:
            bitrate = lossy.default_bitrate
            key = f"quality/{lossy.id}/bitrate"
            if key in values:
                stored_bitrate = coerce_int(values[key])
                if stored_bitrate in lossy.bitrates:
                    bitrate = stored_bitrate
                else:
                    notes.append(
                        f"The saved {lossy.label} bitrate was not valid "
                        "and was reset to its default."
                    )
            qualities[lossy.id] = Quality(bitrate_kbps=bitrate)

        folder = default_folder()
        if "folder" in values:
            stored_folder = values["folder"]
            found_folder = existing_folder(stored_folder)
            if found_folder is None:
                name = f" “{stored_folder}”" if isinstance(stored_folder, str) else ""
                notes.append(
                    f"The saved output folder{name} no longer exists. Using Downloads instead."
                )
            else:
                folder = found_folder

        return cls(format_id=fmt.id, qualities=qualities, folder=folder), tuple(notes)
