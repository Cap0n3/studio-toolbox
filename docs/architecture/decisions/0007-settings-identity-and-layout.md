# 0007: Settings identity is fixed in code; keys are grouped per tool

Status: accepted; implemented (amended 2026-12-08, see end)

## Context

Preferences are stored with QSettings and are separate per tool (C7, E7). On macOS the preferences file
name derives from the organization domain and application name. If these changed when the app moves
from "started by command" to a `.app` bundle, the saved preferences would be lost. The format list and
default locations are unconfirmed and may change.

## Decision

- `__main__` sets `organizationName`, `organizationDomain` and `applicationName` explicitly before any
  QSettings use. They are chosen once and not changed by packaging.
- Keys: `app/...` for the shell, `binaries/<name>/path` for optional overrides, `tools/<tool_id>/...`
  for each tool. Per-format quality lives under `tools/<tool_id>/quality/<format_id>/...`.
- Only strings and integers are stored. Formats are stored by stable id (`"mp3"`), never by index or label.
- `runtime/SettingsStore` reads and writes a group as a plain mapping. Each tool's `prefs.py` (no Qt)
  turns the mapping into a typed dataclass and back, and falls back to defaults for unknown ids, wrong
  types, and folders that no longer exist, reporting what it reset so the view can tell the user.

## Consequences

- Adding or removing a format, or changing a default, never invalidates stored settings.
- Preferences logic is tested without Qt; `SettingsStore` is tested against an INI file in a temp folder.
- A new tool gets isolated settings from its id with no shared schema to edit.
- Trade-off accepted: no schema version and no migration code. If a key's meaning ever changes, use a
  new key name.

## Amendments after implementation (2026-12-08)

- The identity as built: organization name `Studio Toolbox`, domain `studiotoolbox.local`, application
  name `Studio Toolbox` (`__main__.py`). Do not change them.
- Values do not come back typed. The INI backend returns every integer as a string; the macOS plist
  backend returns integers. `SettingsStore.read()` passes through whatever it gets, so each tool's
  `prefs.py` must coerce and validate every value (`int("192")`, known format id, existing folder) and
  fall back to the default when that fails. Unit-test `from_mapping` with both `192` and `"192"`.
- `SettingsStore.write()` rejects anything but `str` and `int` (including `bool`); store flags as
  strings or 0/1.
