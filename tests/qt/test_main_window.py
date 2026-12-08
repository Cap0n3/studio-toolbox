import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QLabel

from studio_toolbox.app.context import AppContext
from studio_toolbox.app.main_window import MainWindow
from studio_toolbox.app.tool import ToolDefinition
from studio_toolbox.app.widgets.missing_tools_banner import MissingToolsBanner
from studio_toolbox.core.binaries import Binary
from studio_toolbox.core.jobs import ProcessSpec
from studio_toolbox.runtime.binary_service import BinaryService
from studio_toolbox.runtime.job_runner import JobRunner
from studio_toolbox.tools.convert.view import ConvertView
from studio_toolbox.tools.registry import TOOLS


def tool(tool_id: str, title: str, *required: Binary) -> ToolDefinition:
    return ToolDefinition(
        id=tool_id,
        title=title,
        icon=None,
        required_binaries=frozenset(required),
        create_view=lambda context: QLabel(f"view of {tool_id}"),
    )


FIRST = tool("first", "First Tool", Binary.FFMPEG)
SECOND = tool("second", "Second Tool", Binary.YTDLP)


@pytest.fixture
def settings(tmp_path):
    return QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)


@pytest.fixture
def context(qtbot, fake_bin_dir, settings):
    binaries = BinaryService(search_dirs=(str(fake_bin_dir),), path_env="")
    jobs = JobRunner(binaries)
    yield AppContext(binaries=binaries, jobs=jobs, settings=settings)
    jobs.shutdown()
    binaries.shutdown()


def open_window(qtbot, context, tools=(FIRST, SECOND)) -> MainWindow:
    window = MainWindow(context, tools)
    qtbot.addWidget(window)
    window.show()
    return window


def banners(window) -> list[MissingToolsBanner]:
    pages = [window.pages.widget(i) for i in range(window.pages.count())]
    return [page.findChild(MissingToolsBanner) for page in pages]


def test_each_tool_gets_a_sidebar_entry_and_a_page(qtbot, context):
    window = open_window(qtbot, context)
    assert [window.sidebar.item(i).text() for i in range(window.sidebar.count())] == [
        "First Tool",
        "Second Tool",
    ]
    assert window.pages.count() == 2
    assert window.sidebar.currentRow() == 0

    window.sidebar.setCurrentRow(1)
    assert window.pages.currentIndex() == 1
    labels = window.pages.currentWidget().findChildren(QLabel)
    assert "view of second" in [label.text() for label in labels]


def test_a_third_tool_needs_no_shell_change(qtbot, context):
    window = open_window(qtbot, context, (FIRST, SECOND, tool("third", "Third Tool")))
    assert window.sidebar.count() == 3 and window.pages.count() == 3


def test_each_page_has_a_banner_for_its_own_tools(qtbot, context, fake_bin_dir):
    (fake_bin_dir / "yt-dlp").unlink()
    context.binaries.refresh_paths()
    window = open_window(qtbot, context)
    first, second = banners(window)

    assert first.isHidden()  # ffmpeg is there; a missing yt-dlp does not concern it
    window.sidebar.setCurrentRow(1)
    assert second.isVisible()
    assert "brew install yt-dlp" in second.label.text()


def test_the_real_registry_builds(qtbot, context):
    window = open_window(qtbot, context, TOOLS)
    assert [tool.id for tool in TOOLS] == ["convert", "extract"]
    assert window.sidebar.item(0).text() == "Convert Audio"
    assert window.pages.widget(0).findChild(ConvertView) is not None
    window.sidebar.setCurrentRow(1)  # the placeholder page works as navigation target
    assert window.pages.currentIndex() == 1


def test_window_state_is_remembered(qtbot, context):
    window = open_window(qtbot, context)
    window.resize(640, 480)  # fits the offscreen screen, so it is restored exactly
    window.sidebar.setCurrentRow(1)
    window.close()

    stored = context.app_settings().read()
    assert stored["last_tool"] == "second"
    assert isinstance(stored["geometry"], str) and stored["geometry"]

    reopened = open_window(qtbot, context)
    assert reopened.sidebar.currentRow() == 1
    assert (reopened.width(), reopened.height()) == (640, 480)


def test_unknown_last_tool_and_bad_geometry_are_ignored(qtbot, context):
    context.app_settings().write({"last_tool": "removed-tool", "geometry": "not hex"})
    window = open_window(qtbot, context)
    assert window.sidebar.currentRow() == 0


# -- quitting ----------------------------------------------------------------------


def long_job(tmp_path, lines):
    partial = tmp_path / ".x.partial.mp3"

    def pipeline():
        try:
            yield ProcessSpec(
                Binary.FFMPEG,
                (f"touch:{partial}", "out:started", "sleep:60"),
                on_stdout_line=lines.append,
            )
        finally:
            partial.unlink(missing_ok=True)

    return partial, pipeline()


def start_long_job(qtbot, context, tmp_path):
    lines = []
    partial, pipeline = long_job(tmp_path, lines)
    context.jobs.start(pipeline)
    qtbot.waitUntil(lambda: "started" in lines, timeout=10_000)
    assert partial.exists()
    return partial


def test_closing_without_a_job_asks_nothing(qtbot, context, monkeypatch):
    window = open_window(qtbot, context)
    monkeypatch.setattr(window, "_confirm_quit", lambda: pytest.fail("must not ask"))
    assert window.close() is True
    assert not window.isVisible()


def test_declining_the_quit_question_keeps_the_job_running(qtbot, context, tmp_path, monkeypatch):
    window = open_window(qtbot, context)
    partial = start_long_job(qtbot, context, tmp_path)
    monkeypatch.setattr(window, "_confirm_quit", lambda: False)

    assert window.close() is False
    assert window.isVisible()
    assert context.jobs.is_busy
    assert partial.exists()


def test_confirming_quit_cancels_the_job_then_closes(qtbot, context, tmp_path, monkeypatch):
    window = open_window(qtbot, context)
    partial = start_long_job(qtbot, context, tmp_path)
    asked = []
    monkeypatch.setattr(window, "_confirm_quit", lambda: asked.append(None) or True)

    assert window.close() is False  # not yet: the job is being cancelled
    assert window.isVisible()
    window.close()  # an impatient second attempt does not ask again
    assert len(asked) == 1

    qtbot.waitUntil(lambda: not window.isVisible(), timeout=3000)
    assert not context.jobs.is_busy
    assert not partial.exists()  # the pipeline cleaned up before the window went


def test_close_without_asking_closes_at_once(qtbot, context, tmp_path, monkeypatch):
    window = open_window(qtbot, context)
    partial = start_long_job(qtbot, context, tmp_path)
    monkeypatch.setattr(window, "_confirm_quit", lambda: pytest.fail("must not ask"))

    window.close_without_asking()
    assert not window.isVisible()

    context.jobs.shutdown()  # what aboutToQuit does next
    assert not context.jobs.is_busy
    assert not partial.exists()
