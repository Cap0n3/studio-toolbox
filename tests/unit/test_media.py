import json

import pytest

from studio_toolbox.core.media import MediaInfo, ProbeError, parse_ffprobe_json


def test_pcm_24bit_wav(fixture_text):
    assert parse_ffprobe_json(fixture_text("ffprobe/wav_24bit_48k.json")) == MediaInfo(
        duration_s=2.0,
        format_name="wav",
        codec="pcm_s24le",
        sample_rate=48000,
        channels=1,
        bit_depth=24,
        is_float=False,
    )


@pytest.mark.parametrize(
    ("fixture", "bit_depth"), [("flac_24bit.json", 24), ("flac_16bit.json", 16)]
)
def test_flac_depth_comes_from_raw_sample_bits(fixture_text, fixture, bit_depth):
    info = parse_ffprobe_json(fixture_text(f"ffprobe/{fixture}"))
    assert (info.codec, info.bit_depth, info.is_float) == ("flac", bit_depth, False)


def test_float_wav(fixture_text):
    info = parse_ffprobe_json(fixture_text("ffprobe/wav_float32.json"))
    assert info.codec == "pcm_f32le"
    assert info.is_float is True
    assert info.bit_depth == 32


@pytest.mark.parametrize(
    ("fixture", "codec", "format_name"),
    [("mp3_192k.json", "mp3", "mp3"), ("m4a_aac.json", "aac", "mov,mp4,m4a,3gp,3g2,mj2")],
)
def test_lossy_sources_have_no_bit_depth(fixture_text, fixture, codec, format_name):
    info = parse_ffprobe_json(fixture_text(f"ffprobe/{fixture}"))
    assert (info.codec, info.format_name) == (codec, format_name)
    assert info.bit_depth is None
    assert info.is_float is True  # ffmpeg decodes them to float samples
    assert info.duration_s == pytest.approx(2.0, abs=0.1)


def test_video_file_with_audio_is_described_by_its_audio_stream(fixture_text):
    info = parse_ffprobe_json(fixture_text("ffprobe/video_with_audio.json"))
    assert info.codec == "aac"
    assert info.channels == 1


def test_no_audio_stream_is_rejected_with_a_reason(fixture_text):
    with pytest.raises(ProbeError, match="No audio"):
        parse_ffprobe_json(fixture_text("ffprobe/video_without_audio.json"))


@pytest.mark.parametrize("text", ["", "not json", "[]", "{}", '{"streams": "x"}'])
def test_unusable_output_is_rejected(text):
    with pytest.raises(ProbeError):
        parse_ffprobe_json(text)


def test_stream_duration_is_used_when_the_container_has_none():
    text = json.dumps(
        {
            "streams": [{"codec_type": "audio", "codec_name": "opus", "duration": "12.5"}],
            "format": {"format_name": "ogg", "duration": "N/A"},
        }
    )
    assert parse_ffprobe_json(text).duration_s == 12.5


def test_missing_values_become_none():
    text = json.dumps({"streams": [{"codec_type": "audio"}], "format": {}})
    assert parse_ffprobe_json(text) == MediaInfo(
        duration_s=None,
        format_name="",
        codec="",
        sample_rate=None,
        channels=None,
        bit_depth=None,
        is_float=False,
    )
