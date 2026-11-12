"""Integracion con el FFmpeg real sobre audio sintetico (`lavfi`).

Se salta si `ffmpeg`/`ffprobe` no estan en el PATH. Cada test tarda decimas
de segundo: los audios son de pocos segundos.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from app.core.config import Settings
from app.services.audio.ffmpeg import FFmpegRunner, product_suffix
from app.services.audio.streaming import FFmpegStream

pytestmark = pytest.mark.ffmpeg

_HAS_FFMPEG = shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None


@pytest.fixture(autouse=True)
def _require_ffmpeg() -> None:
    if not _HAS_FFMPEG:
        pytest.skip("ffmpeg/ffprobe no estan en el PATH")


@pytest.fixture
def runner(settings: Settings) -> FFmpegRunner:
    return FFmpegRunner(settings)


def _synth(path: Path, *, seconds: float = 3.0, silence: float = 0.0, rate: int = 16_000) -> Path:
    """Tono de 440 Hz (+ silencio + tono si `silence`) en el contenedor de `path`."""
    if silence:
        graph = (
            f"sine=frequency=440:sample_rate={rate}:duration={seconds}[a];"
            f"anullsrc=r={rate}:cl=mono,atrim=duration={silence}[s];"
            f"sine=frequency=440:sample_rate={rate}:duration={seconds}[b];"
            "[a][s][b]concat=n=3:v=0:a=1[out]"
        )
        command = [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "anullsrc=r=16000:cl=mono",
        ]
        command = [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-filter_complex",
            graph,
            "-map",
            "[out]",
        ]
    else:
        command = [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=440:sample_rate={rate}:duration={seconds}",
        ]
    if path.suffix == ".mp3":
        command += ["-c:a", "libmp3lame", "-b:a", "64k"]
    elif path.suffix == ".m4a":
        command += ["-c:a", "aac", "-b:a", "96k"]
    elif path.suffix == ".ogg":
        # `tono_opus.ogg` -> Opus (notas de voz de WhatsApp); si no, Vorbis.
        codec = "libopus" if "opus" in path.stem else "libvorbis"
        command += ["-c:a", codec, "-b:a", "48k"]
    command.append(str(path))
    subprocess.run(command, check=True, capture_output=True)
    return path


@pytest.mark.parametrize(("name", "codec"), [("tono_opus.ogg", "opus"), ("tono.ogg", "vorbis")])
def test_ogg_is_read_normalised_and_cut_into_m4a(
    runner: FFmpegRunner, tmp_path: Path, name: str, codec: str
) -> None:
    """Un `.ogg` (Opus o Vorbis) recorre toda la cadena de una grabacion."""
    source = _synth(tmp_path / name, seconds=3.0)

    info = runner.probe(source)
    assert info.codec == codec
    assert abs(info.duration_seconds - 3.0) <= 0.1

    # Lo que consume Whisper: WAV mono a 16 kHz.
    wav = runner.convert_to_wav(source, tmp_path / "normalized.wav", sample_rate=16_000, channels=1)
    normalised = runner.probe(wav)
    assert (normalised.sample_rate, normalised.channels) == (16_000, 1)
    assert abs(normalised.duration_seconds - 3.0) <= 0.1

    assert runner.waveform(source, buckets=4).peaks[0] > 0.05

    # Al cortar, un .ogg no se copia: el producto es AAC en .m4a.
    assert product_suffix(source) == ".m4a"
    part = tmp_path / "parte.m4a"
    runner.cut(source, part, start=0.5, end=2.0, info=info)
    result = runner.probe(part)
    assert result.codec == "aac"
    assert abs(result.duration_seconds - 1.5) <= 0.15


@pytest.mark.parametrize(("suffix", "tolerance"), [(".wav", 0.01), (".mp3", 0.05), (".m4a", 0.15)])
def test_cut_keeps_the_requested_duration(
    runner: FFmpegRunner, tmp_path: Path, suffix: str, tolerance: float
) -> None:
    source = _synth(tmp_path / f"tono{suffix}", seconds=3.0)
    info = runner.probe(source)
    destination = tmp_path / f"parte{product_suffix(source)}"
    seen: list[float] = []

    runner.cut(source, destination, start=0.5, end=2.0, info=info, progress=seen.append)

    result = runner.probe(destination)
    assert abs(result.duration_seconds - 1.5) <= tolerance
    assert result.codec == info.codec  # copy: mismo codec
    assert seen[-1] == 1.0
    assert seen == sorted(seen)


def test_exact_cut_reencodes_to_aac(runner: FFmpegRunner, tmp_path: Path) -> None:
    source = _synth(tmp_path / "tono.mp3", seconds=3.0)
    info = runner.probe(source)

    runner.cut(source, tmp_path / "parte.m4a", start=1.0, end=2.0, info=info, copy=False)

    result = runner.probe(tmp_path / "parte.m4a")
    assert result.codec == "aac"
    assert abs(result.duration_seconds - 1.0) <= 0.1


def test_concat_of_compatible_files_is_a_copy_whose_duration_adds_up(
    runner: FFmpegRunner, tmp_path: Path
) -> None:
    a = _synth(tmp_path / "a.m4a", seconds=2.0)
    b = _synth(tmp_path / "b.m4a", seconds=3.0)
    infos = [runner.probe(a), runner.probe(b)]

    runner.concat([a, b], tmp_path / "union.m4a", infos=infos, list_file=tmp_path / "c.txt")

    result = runner.probe(tmp_path / "union.m4a")
    assert result.codec == "aac"
    assert abs(result.duration_seconds - 5.0) <= 0.15


def test_concat_of_different_rates_reencodes(runner: FFmpegRunner, tmp_path: Path) -> None:
    a = _synth(tmp_path / "a.wav", seconds=2.0, rate=16_000)
    b = _synth(tmp_path / "b.wav", seconds=2.0, rate=44_100)
    infos = [runner.probe(a), runner.probe(b)]

    runner.concat([a, b], tmp_path / "union.m4a", infos=infos, list_file=tmp_path / "c.txt")

    result = runner.probe(tmp_path / "union.m4a")
    assert result.codec == "aac"
    assert result.sample_rate == 44_100
    assert abs(result.duration_seconds - 4.0) <= 0.15


def test_keep_ranges_removes_the_middle(runner: FFmpegRunner, tmp_path: Path) -> None:
    source = _synth(tmp_path / "tono.wav", seconds=6.0)
    info = runner.probe(source)

    runner.keep_ranges(
        source,
        tmp_path / "recorte.wav",
        [(0.0, 2.0), (4.0, 6.0)],
        info=info,
        workdir=tmp_path / "work",
    )

    result = runner.probe(tmp_path / "recorte.wav")
    assert abs(result.duration_seconds - 4.0) <= 0.02


def test_enhance_keeps_duration_without_silence_removal(
    runner: FFmpegRunner, tmp_path: Path
) -> None:
    source = _synth(tmp_path / "tono.wav", seconds=3.0)
    info = runner.probe(source)
    seen: list[float] = []

    runner.enhance(source, tmp_path / "mejor.m4a", info=info, progress=seen.append)

    result = runner.probe(tmp_path / "mejor.m4a")
    assert result.codec == "aac"
    assert abs(result.duration_seconds - 3.0) <= 0.15
    assert seen[-1] == 1.0


def test_enhance_with_silence_removal_shortens_the_audio(
    runner: FFmpegRunner, tmp_path: Path
) -> None:
    source = _synth(tmp_path / "tono_silencio.wav", seconds=1.0, silence=4.0)
    info = runner.probe(source)
    assert abs(info.duration_seconds - 6.0) <= 0.05

    runner.enhance(
        source,
        tmp_path / "mejor.m4a",
        info=info,
        normalize=False,
        denoise=False,
        highpass=False,
        remove_silence=True,
    )

    # El silencio de 4 s queda en ~1,5 s (1 s copiado + 0,5 s conservado).
    result = runner.probe(tmp_path / "mejor.m4a")
    assert 3.0 <= result.duration_seconds <= 4.0


def test_waveform_shows_tone_and_silence(runner: FFmpegRunner, tmp_path: Path) -> None:
    source = _synth(tmp_path / "tono_silencio.wav", seconds=1.0, silence=4.0)

    waveform = runner.waveform(source, buckets=6)

    assert waveform.buckets == 6
    assert abs(waveform.duration - 6.0) <= 0.05
    # La fuente `sine` genera con amplitud 1/8.
    assert waveform.peaks[0] > 0.1  # tono
    assert waveform.peaks[2] < 0.01  # silencio
    assert waveform.peaks[5] > 0.1  # tono


def test_download_stream_emits_bytes_and_dies_on_close(
    runner: FFmpegRunner, tmp_path: Path
) -> None:
    source = _synth(tmp_path / "tono.wav", seconds=3.0)

    process = runner.transcode_stream(source, "mp3")
    stream = FFmpegStream(process)
    first = stream.start()
    stream.close()

    assert first.startswith(b"ID3") or first[:2] == b"\xff\xfb" or len(first) > 0
    assert process.poll() is not None


def test_download_stream_full_mp4_is_playable(runner: FFmpegRunner, tmp_path: Path) -> None:
    source = _synth(tmp_path / "tono.wav", seconds=2.0)

    stream = FFmpegStream(runner.transcode_stream(source, "m4a"))
    data = b"".join(stream.iter_chunks())
    stream.close()
    (tmp_path / "descarga.m4a").write_bytes(data)

    result = runner.probe(tmp_path / "descarga.m4a")
    assert result.codec == "aac"
    assert abs(result.duration_seconds - 2.0) <= 0.2
