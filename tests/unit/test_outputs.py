import errno
import os
import re

import pytest

from studio_toolbox.core import outputs
from studio_toolbox.core.failures import FailureKind
from studio_toolbox.core.outputs import (
    ConflictPolicy,
    check_destination,
    discard,
    finalize,
    partial_path,
    sanitize_filename,
)

KEEP_BOTH = ConflictPolicy.KEEP_BOTH


def make_partial(folder, stem="take1", ext="mp3", content=b"new audio"):
    partial = partial_path(folder, stem, ext)
    partial.write_bytes(content)
    return partial


# -- partial_path ---------------------------------------------------------------


def test_partial_path_is_hidden_unique_and_keeps_the_extension(tmp_path):
    first = partial_path(tmp_path, "take1", "mp3")
    second = partial_path(tmp_path, "take1", "mp3")
    assert first.parent == tmp_path
    assert re.fullmatch(r"\.take1\.[0-9a-f]{8}\.partial\.mp3", first.name)
    assert first != second
    assert not first.exists()


def test_partial_path_fits_the_name_limit_for_long_stems(tmp_path):
    partial = partial_path(tmp_path, "é" * 200, "flac")  # 400 bytes of stem
    assert len(partial.name.encode("utf-8")) <= 255
    assert partial.name.endswith(".partial.flac")
    partial.write_bytes(b"")  # the file system accepts the name


# -- finalize ---------------------------------------------------------------------


def test_finalize_gives_the_plain_name_when_it_is_free(tmp_path):
    partial = make_partial(tmp_path)
    final = finalize(partial, tmp_path, "take1", "mp3", KEEP_BOTH)
    assert final == tmp_path / "take1.mp3"
    assert final.read_bytes() == b"new audio"
    assert not partial.exists()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["take1.mp3"]


def test_finalize_never_replaces_existing_files(tmp_path):
    (tmp_path / "take1.mp3").write_bytes(b"original")
    (tmp_path / "take1 (1).mp3").write_bytes(b"earlier copy")
    final = finalize(make_partial(tmp_path), tmp_path, "take1", "mp3", KEEP_BOTH)
    assert final == tmp_path / "take1 (2).mp3"
    assert final.read_bytes() == b"new audio"
    assert (tmp_path / "take1.mp3").read_bytes() == b"original"
    assert (tmp_path / "take1 (1).mp3").read_bytes() == b"earlier copy"


def test_finalize_treats_directories_and_dangling_links_as_taken(tmp_path):
    (tmp_path / "take1.mp3").mkdir()
    (tmp_path / "take1 (1).mp3").symlink_to(tmp_path / "nowhere")
    final = finalize(make_partial(tmp_path), tmp_path, "take1", "mp3", KEEP_BOTH)
    assert final == tmp_path / "take1 (2).mp3"


@pytest.mark.parametrize("link_errno", [errno.ENOTSUP, errno.EPERM])
def test_finalize_falls_back_to_rename_without_hard_links(tmp_path, monkeypatch, link_errno):
    def no_hard_links(src, dst):
        raise OSError(link_errno, os.strerror(link_errno))

    monkeypatch.setattr(outputs.os, "link", no_hard_links)
    (tmp_path / "take1.mp3").write_bytes(b"original")
    partial = make_partial(tmp_path)
    final = finalize(partial, tmp_path, "take1", "mp3", KEEP_BOTH)
    assert final == tmp_path / "take1 (1).mp3"
    assert final.read_bytes() == b"new audio"
    assert (tmp_path / "take1.mp3").read_bytes() == b"original"
    assert not partial.exists()


def test_finalize_raises_other_errors_and_leaves_the_partial(tmp_path, monkeypatch):
    def denied(src, dst):
        raise PermissionError(errno.EACCES, "Permission denied")

    monkeypatch.setattr(outputs.os, "link", denied)
    partial = make_partial(tmp_path)
    with pytest.raises(PermissionError):
        finalize(partial, tmp_path, "take1", "mp3", KEEP_BOTH)
    assert partial.exists()
    assert not (tmp_path / "take1.mp3").exists()


def test_finalize_raises_when_the_partial_is_missing(tmp_path):
    with pytest.raises(FileNotFoundError):
        finalize(tmp_path / ".gone.partial.mp3", tmp_path, "take1", "mp3", KEEP_BOTH)


# -- discard ----------------------------------------------------------------------


def test_discard_removes_the_file(tmp_path):
    partial = make_partial(tmp_path)
    discard(partial)
    assert not partial.exists()


def test_discard_accepts_a_missing_file(tmp_path):
    discard(tmp_path / "never-created.partial.mp3")


def test_discard_logs_instead_of_raising(tmp_path, caplog):
    folder = tmp_path / "a-folder"
    folder.mkdir()
    discard(folder)  # unlink() of a directory fails
    assert folder.exists()
    assert "Could not remove partial file" in caplog.text


# -- sanitize_filename ----------------------------------------------------------


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("Video Title", "Video Title"),
        ("AC/DC: Live", "AC-DC- Live"),
        ("  spaced \t out \n title  ", "spaced out title"),
        ("...hidden", "hidden"),
        ("bell\x07and\x00null", "bell-and-null"),
        ("Ünïcødé 日本語 🎵", "Ünïcødé 日本語 🎵"),
        ('quotes "and" <brackets>?*', 'quotes "and" <brackets>?*'),  # all valid on macOS
        ("", "audio"),
        ("   ", "audio"),
        ("...", "audio"),
    ],
)
def test_sanitize_filename(title, expected):
    assert sanitize_filename(title) == expected


def test_sanitize_filename_limits_length_without_splitting_characters(tmp_path):
    name = sanitize_filename("日" * 300)
    assert 0 < len(name.encode("utf-8")) <= 200
    assert set(name) == {"日"}
    (tmp_path / f"{name} (12).flac").write_bytes(b"")  # still a valid file name


# -- check_destination ----------------------------------------------------------


def test_check_destination_accepts_a_writable_folder(tmp_path):
    assert check_destination(tmp_path) is None


def test_check_destination_rejects_a_missing_folder(tmp_path):
    failure = check_destination(tmp_path / "missing")
    assert failure.kind is FailureKind.NOT_WRITABLE
    assert "does not exist" in failure.message
    assert str(tmp_path / "missing") in failure.message


def test_check_destination_rejects_a_file(tmp_path):
    (tmp_path / "file.txt").write_text("x")
    failure = check_destination(tmp_path / "file.txt")
    assert failure.kind is FailureKind.NOT_WRITABLE
    assert "not a folder" in failure.message


@pytest.mark.skipif(os.geteuid() == 0, reason="root can write anywhere")
def test_check_destination_rejects_a_read_only_folder(tmp_path):
    folder = tmp_path / "read-only"
    folder.mkdir()
    folder.chmod(0o555)
    try:
        failure = check_destination(folder)
    finally:
        folder.chmod(0o755)
    assert failure.kind is FailureKind.NOT_WRITABLE
    assert "cannot be written to" in failure.message
    assert failure.stops_batch is True
