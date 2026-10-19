"""Tests de la lectura de la salida de ffprobe (sin ejecutar ffprobe)."""

from __future__ import annotations

from pathlib import Path

from app.services.audio.ffmpeg import FFmpegRunner


def test_tags_are_merged_and_lowercased(tmp_path: Path) -> None:
    payload = {
        "format": {
            "duration": "5920.248",
            "size": "1234",
            "format_name": "mp3",
            "tags": {"TDRC": "2026-09-10", "Encoder": "Lavf61"},
        },
        "streams": [
            {
                "codec_type": "audio",
                "codec_name": "mp3",
                "sample_rate": "44100",
                "channels": "2",
                "tags": {"creation_time": "2026-09-10T18:32:48.000000Z", "tdrc": "1999"},
            }
        ],
    }

    info = FFmpegRunner._build_media_info(tmp_path / "clase.mp3", payload)

    assert info.tags["creation_time"] == "2026-09-10T18:32:48.000000Z"
    assert info.tags["tdrc"] == "2026-09-10"  # el contenedor gana sobre la pista
    assert info.tags["encoder"] == "Lavf61"
    assert info.duration_seconds == 5920.248
    assert info.size_bytes == 1234
    assert info.has_audio_stream is True


def test_missing_tags_give_an_empty_mapping(tmp_path: Path) -> None:
    payload = {"format": {"duration": "1.0"}, "streams": [{"codec_type": "audio"}]}

    info = FFmpegRunner._build_media_info(tmp_path / "clase.wav", payload)

    assert info.tags == {}
    assert info.has_audio_stream is True


def test_video_without_audio_stream(tmp_path: Path) -> None:
    payload = {
        "format": {"duration": "2.0", "tags": {"x": 1}},
        "streams": [{"codec_type": "video"}],
    }

    info = FFmpegRunner._build_media_info(tmp_path / "clase.mp4", payload)

    assert info.has_audio_stream is False
    assert info.tags == {"x": "1"}
