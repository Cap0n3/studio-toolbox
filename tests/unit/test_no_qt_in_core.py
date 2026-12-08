"""The Qt-free rule for core/ and for every tool's pipeline.py and prefs.py."""

import subprocess
import sys
from pathlib import Path

import studio_toolbox

PACKAGE_DIR = Path(studio_toolbox.__file__).parent


def _qt_free_modules() -> list[str]:
    files = [
        *sorted((PACKAGE_DIR / "core").glob("*.py")),
        *sorted((PACKAGE_DIR / "tools").glob("*/pipeline.py")),
        *sorted((PACKAGE_DIR / "tools").glob("*/prefs.py")),
    ]
    return [
        ".".join(("studio_toolbox", *path.relative_to(PACKAGE_DIR).with_suffix("").parts))
        for path in files
        if path.name != "__init__.py"
    ]


def test_core_modules_are_found():
    modules = _qt_free_modules()
    assert "studio_toolbox.core.binaries" in modules
    assert "studio_toolbox.core.jobs" in modules


def test_qt_free_modules_do_not_import_qt():
    modules = _qt_free_modules()
    code = (
        "import importlib, sys\n"
        f"for name in {modules!r}:\n"
        "    importlib.import_module(name)\n"
        "loaded = sorted(m for m in sys.modules if m.split('.')[0] in ('PySide6', 'shiboken6'))\n"
        "print(loaded)\n"
        "sys.exit(1 if loaded else 0)\n"
    )
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
