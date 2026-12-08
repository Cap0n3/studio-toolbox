from PySide6.QtCore import QSettings

from studio_toolbox.core.binaries import Binary
from studio_toolbox.runtime.binary_service import BinaryService, BinaryStatus
from studio_toolbox.runtime.settings import SettingsStore

VERSION_SCRIPT = "#!/bin/sh\necho '{name} version 1.2.3 Copyright'\necho 'built with something'\n"


def install(make_executable, directory, binary: Binary, script: str | None = None):
    script = script or VERSION_SCRIPT.format(name=binary.executable)
    return make_executable(directory, binary.executable, script)


def service_for(directory, **kwargs) -> BinaryService:
    return BinaryService(search_dirs=(str(directory),), path_env="", **kwargs)


def wait_for_versions(qtbot, service: BinaryService, *binaries: Binary) -> None:
    # waitUntil treats a None result as success, so the condition must be a bool.
    qtbot.waitUntil(
        lambda: all(service.status(b).version is not None for b in binaries), timeout=5000
    )


def count_changes(service: BinaryService) -> list[None]:
    changes: list[None] = []
    service.changed.connect(lambda: changes.append(None))
    return changes


def test_missing_tools_are_a_state_not_an_error(qtbot, tmp_path):
    service = service_for(tmp_path)
    assert service.status(Binary.FFMPEG) == BinaryStatus(path=None, version=None)
    assert service.missing([Binary.FFMPEG, Binary.YTDLP]) == [Binary.FFMPEG, Binary.YTDLP]
    assert service.missing([]) == []


def test_paths_are_known_right_after_construction(qtbot, tmp_path, make_executable):
    ffmpeg = install(make_executable, tmp_path, Binary.FFMPEG)
    service = service_for(tmp_path)
    assert service.status(Binary.FFMPEG) == BinaryStatus(path=ffmpeg, version=None)
    assert service.missing(Binary) == [Binary.FFPROBE, Binary.YTDLP]


def test_refresh_paths_notices_an_install_and_a_removal(qtbot, tmp_path, make_executable):
    service = service_for(tmp_path)
    changes = count_changes(service)

    service.refresh_paths()
    assert changes == []  # nothing is different

    ytdlp = install(make_executable, tmp_path, Binary.YTDLP)
    service.refresh_paths()
    assert service.status(Binary.YTDLP).path == ytdlp
    assert len(changes) == 1

    ytdlp.unlink()
    service.refresh_paths()
    assert service.missing([Binary.YTDLP]) == [Binary.YTDLP]
    assert len(changes) == 2


def test_refresh_fetches_versions_in_the_background(qtbot, tmp_path, make_executable):
    install(make_executable, tmp_path, Binary.FFMPEG)
    install(make_executable, tmp_path, Binary.YTDLP, "#!/bin/sh\necho 2026.08.19\n")
    service = service_for(tmp_path)

    service.refresh()
    assert service.status(Binary.FFMPEG).version is None  # not blocking
    wait_for_versions(qtbot, service, Binary.FFMPEG, Binary.YTDLP)
    assert service.status(Binary.FFMPEG).version == "ffmpeg version 1.2.3 Copyright"
    assert service.status(Binary.YTDLP).version == "2026.08.19"
    assert service.status(Binary.FFPROBE) == BinaryStatus(None, None)


def test_version_arguments_per_tool(qtbot, tmp_path, make_executable):
    echo_arguments = '#!/bin/sh\necho "args: $*"\n'
    for binary in Binary:
        install(make_executable, tmp_path, binary, echo_arguments)
    service = service_for(tmp_path)
    service.refresh()
    wait_for_versions(qtbot, service, *Binary)
    assert service.status(Binary.FFMPEG).version == "args: -version"
    assert service.status(Binary.FFPROBE).version == "args: -version"
    assert service.status(Binary.YTDLP).version == "args: --version"


def test_changed_is_emitted_when_a_version_arrives(qtbot, tmp_path, make_executable):
    install(make_executable, tmp_path, Binary.FFMPEG)
    service = service_for(tmp_path)
    with qtbot.waitSignal(service.changed, timeout=5000):
        service.refresh()
    assert service.status(Binary.FFMPEG).version


def test_broken_tool_is_present_but_has_no_version(qtbot, tmp_path, make_executable):
    ffmpeg = install(make_executable, tmp_path, Binary.FFMPEG, "#!/bin/sh\nexit 1\n")
    install(make_executable, tmp_path, Binary.FFPROBE)
    service = service_for(tmp_path)
    service.refresh()
    wait_for_versions(qtbot, service, Binary.FFPROBE)
    qtbot.wait(100)
    assert service.status(Binary.FFMPEG) == BinaryStatus(path=ffmpeg, version=None)


def test_version_is_forgotten_when_the_tool_moves(qtbot, tmp_path, make_executable):
    first = install(make_executable, tmp_path / "a", Binary.FFMPEG)
    second = install(make_executable, tmp_path / "b", Binary.FFMPEG)
    service = BinaryService(search_dirs=(str(tmp_path / "a"), str(tmp_path / "b")), path_env="")
    service.refresh()
    wait_for_versions(qtbot, service, Binary.FFMPEG)

    first.unlink()
    service.refresh_paths()
    assert service.status(Binary.FFMPEG) == BinaryStatus(path=second, version=None)


def test_override_from_settings_wins(qtbot, tmp_path, make_executable):
    install(make_executable, tmp_path / "brew", Binary.FFMPEG)
    custom = make_executable(tmp_path / "custom", "ffmpeg-nightly")
    overrides = SettingsStore(
        "binaries", QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    )
    overrides.write({"ffmpeg/path": str(custom)})

    service = service_for(tmp_path / "brew", overrides=overrides)
    assert service.status(Binary.FFMPEG).path == custom

    overrides.write({"ffmpeg/path": str(tmp_path / "gone")})
    service.refresh_paths()
    assert service.status(Binary.FFMPEG).path == tmp_path / "brew" / "ffmpeg"


def test_inherited_path_is_the_last_resort(qtbot, tmp_path, make_executable, monkeypatch):
    on_path = install(make_executable, tmp_path / "on-path", Binary.FFPROBE)
    monkeypatch.setenv("PATH", str(tmp_path / "on-path"))
    service = BinaryService(search_dirs=(str(tmp_path / "empty"),))
    assert service.status(Binary.FFPROBE).path == on_path


def test_shutdown_stops_running_version_checks(qtbot, tmp_path, make_executable):
    marker = tmp_path / "finished"
    slow = f"#!/bin/sh\nsleep 5\ntouch '{marker}'\necho late\n"
    install(make_executable, tmp_path, Binary.FFMPEG, slow)
    service = service_for(tmp_path)
    changes = count_changes(service)
    service.refresh()
    qtbot.wait(200)

    service.shutdown()

    qtbot.wait(200)
    assert service.status(Binary.FFMPEG).version is None
    assert changes == []
    assert not marker.exists()
