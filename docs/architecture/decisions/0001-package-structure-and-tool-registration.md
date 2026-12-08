# 0001: Package structure and static tool registration

Status: accepted (initial design)

## Context

The brief asks for a modular app where further tools can be added "without significant architectural
changes", for one user, kept lightweight. Two tools exist in v1. Command building and output parsing
must be testable without Qt.

## Options

1. **Layered single package with a static tool list.** `core` (no Qt), `runtime` (QtCore), `app`
   (shell), `tools/<name>`; the shell iterates a tuple of `ToolDefinition`.
2. **Plugin discovery** (entry points or directory scanning). Tools load without touching shared code.
3. **Flat package**, each feature a widget that owns its QProcess calls.

## Decision

Option 1. A tool is a package with a Qt-free `pipeline.py` and `prefs.py`, a `view.py`, and a `tool.py`
exporting a `ToolDefinition` (id, title, icon, required binaries, view factory). `tools/registry.py`
lists them. The shell gives each tool a sidebar entry, a page, and a missing-tools banner. Dependencies
point one way: `core <- runtime <- app <- tools`. Tools do not import each other.

## Consequences

- Adding a tool is a new package and one line; the shell is untouched.
- The no-Qt rule for `core`, `pipeline.py` and `prefs.py` is enforced by a test, not by convention.
- Trade-off accepted: a tool cannot be added without editing `registry.py`, and there is no isolation
  between tools. For a personal app whose tools all live in this repository, discovery would be
  machinery with no user.
- Option 3 was rejected because it is what makes the logic untestable and the second tool a copy of the
  first.
- Moving to discovery later would replace `registry.py` only.
