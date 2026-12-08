import json
from pathlib import Path

import pytest

from studio_toolbox.core.binaries import Binary
from studio_toolbox.runtime.binary_service import BinaryService
from studio_toolbox.runtime.probe_queue import ProbeQueue

FIXTURES = Path(__file__).parent.parent / "fixtures" / "ffprobe"

WAV = (FIXTURES / "wav_24bit_48k.json").read_text()
NO_AUDIO = (FIXTURES / "video_without_audio.json").read_text()


@pytest.fixture
def binaries(qtbot, scripted_media_dir):
    return BinaryService(search_dirs=(str(scripted_media_dir),), path_env="")


@pytest.fixture
def queue(binaries):
    queue = ProbeQueue(binaries)
    yield queue
    queue.shutdown()


def scripted(folder: Path, name: str, **probe) -> Path:
    path = folder / name
    path.write_text(json.dumps({"probe": probe}))
    return path


def run(qtbot, queue: ProbeQueue, paths, timeout=10_000):
    with qtbot.waitSignal(queue.batch_finished, timeout=timeout) as blocker:
        queue.probe(paths)
    return blocker.args[0]


def test_results_come_back_in_input_order(qtbot, queue, tmp_path):
    paths = [
        scripted(tmp_path, "slow.wav", stdout=WAV, sleep=0.4),
        scripted(tmp_path, "fast.wav", stdout=WAV),
        scripted(tmp_path, "medium.wav", stdout=WAV, sleep=0.2),
    ]
    progress = []
    queue.progress.connect(lambda done, total: progress.append((done, total)))

    results = run(qtbot, queue, paths)

    assert [result.path for result in results] == paths
    assert all(result.media.codec == "pcm_s24le" and result.reason is None for result in results)
    assert progress == [(1, 3), (2, 3), (3, 3)]
    assert not queue.is_busy


def test_rejected_files_carry_a_reason(qtbot, queue, tmp_path):
    paths = [
        scripted(tmp_path, "good.wav", stdout=WAV),
        scripted(tmp_path, "video.mp4", stdout=NO_AUDIO),
        scripted(tmp_path, "corrupt.wav", stdout="{}", exit=1),
        scripted(tmp_path, "garbage.wav", stdout="not json"),
        tmp_path / "notes.txt",
    ]
    paths[-1].write_text("just text")
    good, no_audio, corrupt, garbage, text = run(qtbot, queue, paths)
    assert text.media is None and "damaged or not in a format" in text.reason

    assert good.media is not None and good.reason is None
    assert (no_audio.media, no_audio.reason) == (None, "No audio was found in the file.")
    assert corrupt.media is None and "damaged or not in a format" in corrupt.reason
    assert garbage.media is None and garbage.reason


def test_at_most_four_probes_run_at_once(qtbot, binaries, tmp_path, monkeypatch):
    log = tmp_path / "probe.log"
    monkeypatch.setenv("STB_FAKE_LOG", str(log))
    queue = ProbeQueue(binaries)
    paths = [scripted(tmp_path, f"{n}.wav", stdout=WAV, sleep=0.15) for n in range(10)]

    results = run(qtbot, queue, paths)

    assert len(results) == 10 and all(result.media for result in results)
    events = sorted(
        (float(when), what) for _, what, _, when in map(str.split, log.read_text().splitlines())
    )
    running = peak = 0
    for _, what in events:
        running += 1 if what == "start" else -1
        peak = max(peak, running)
    assert peak == 4  # bounded, and actually parallel


def test_a_probe_that_hangs_is_stopped_and_reported(qtbot, binaries, tmp_path):
    queue = ProbeQueue(binaries, timeout_s=0.3)
    paths = [
        scripted(tmp_path, "hangs.wav", stdout=WAV, sleep=30),
        scripted(tmp_path, "fine.wav", stdout=WAV),
    ]
    hung, fine = run(qtbot, queue, paths, timeout=5000)
    assert (hung.media, hung.reason) == (None, "Reading the file took too long.")
    assert fine.media is not None


def test_missing_ffprobe_rejects_every_file_and_updates_the_service(
    qtbot, tmp_path, binaries, scripted_media_dir
):
    (scripted_media_dir / "ffprobe").unlink()  # uninstalled after the service last looked
    queue = ProbeQueue(binaries)
    results = run(qtbot, queue, [scripted(tmp_path, "a.wav", stdout=WAV)])
    assert results[0].reason == "ffprobe could not be started."
    assert binaries.missing([Binary.FFPROBE]) == [Binary.FFPROBE]


def test_empty_batch_finishes_from_the_event_loop(qtbot, queue):
    batches = []
    queue.batch_finished.connect(batches.append)
    queue.probe([])
    assert batches == []
    qtbot.waitUntil(lambda: batches == [[]], timeout=2000)


def test_one_batch_at_a_time(qtbot, queue, tmp_path):
    path = scripted(tmp_path, "a.wav", stdout=WAV, sleep=0.2)
    with qtbot.waitSignal(queue.batch_finished, timeout=5000):
        queue.probe([path])
        assert queue.is_busy
        with pytest.raises(RuntimeError):
            queue.probe([path])
    assert len(run(qtbot, queue, [path])) == 1  # free again afterwards


def test_shutdown_stops_probes_without_reporting(qtbot, binaries, tmp_path, monkeypatch):
    log = tmp_path / "probe.log"
    monkeypatch.setenv("STB_FAKE_LOG", str(log))
    queue = ProbeQueue(binaries)
    batches = []
    queue.batch_finished.connect(batches.append)
    queue.probe([scripted(tmp_path, f"{n}.wav", stdout=WAV, sleep=1.0) for n in range(6)])
    qtbot.waitUntil(lambda: log.exists() and log.read_text().count("start") == 4, timeout=5000)

    queue.shutdown()

    assert not queue.is_busy
    qtbot.wait(1300)
    assert batches == []
    text = log.read_text()
    assert text.count("start") == 4 and "end" not in text  # none finished, none started later
