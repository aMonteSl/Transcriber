"""Tests de los comandos de FFmpeg sin ejecutar FFmpeg (procesos falsos)."""

from __future__ import annotations

import io
import subprocess
import threading
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest

from app.core.config import Settings
from app.core.exceptions import AudioProcessingError
from app.models.media import MediaInfo
from app.services.audio.ffmpeg import (
    FFmpegRunner,
    build_enhance_filters,
    can_copy_codec,
    can_stream_copy_concat,
    parse_progress_line,
    product_suffix,
    waveform_from_pcm,
    write_concat_list,
)


class FakeProcess:
    """Imita `subprocess.Popen` en modo texto: emite progreso y termina."""

    def __init__(
        self,
        *,
        stdout_lines: list[str] | None = None,
        stderr_lines: list[str] | None = None,
        returncode: int = 0,
        output: Path | None = None,
        hang: bool = False,
    ) -> None:
        self.stdout = io.StringIO("".join(f"{line}\n" for line in (stdout_lines or [])))
        self.stderr = io.StringIO("".join(f"{line}\n" for line in (stderr_lines or [])))
        self.returncode = returncode
        self.killed = False
        self._hang = hang
        if output is not None:
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_bytes(b"producto")

    def wait(self, timeout: float | None = None) -> int:
        if self._hang and not self.killed:
            raise subprocess.TimeoutExpired(cmd="ffmpeg", timeout=timeout or 0)
        return self.returncode

    def kill(self) -> None:
        self.killed = True

    def poll(self) -> int | None:
        return self.returncode


class Recorder:
    """Runner cuyo `_spawn` no arranca nada: guarda el comando y responde con un fake."""

    def __init__(self, settings: Settings, **process_kwargs: Any) -> None:
        self.runner = FFmpegRunner(settings)
        self.commands: list[list[str]] = []
        self.process_kwargs = process_kwargs
        self.progress: list[float] = []

        def _spawn(command: list[str], **kwargs: Any) -> FakeProcess:
            self.commands.append(command)
            output = None
            if command[-1] != "pipe:1":
                output = Path(command[-1])
            return FakeProcess(output=output, **self.process_kwargs)

        self.runner._spawn = _spawn  # type: ignore[method-assign]
        self.runner.ensure_available = lambda: None  # type: ignore[method-assign]

    @property
    def last(self) -> list[str]:
        return self.commands[-1]


def _info(path: Path, **overrides: Any) -> MediaInfo:
    base: dict[str, Any] = {
        "path": path,
        "duration_seconds": 3600.0,
        "sample_rate": 44_100,
        "channels": 2,
        "codec": {".mp3": "mp3", ".wav": "pcm_s16le", ".m4a": "aac", ".mp4": "aac"}.get(
            path.suffix.lower(), "aac"
        ),
        "profile": "LC" if path.suffix.lower() in (".m4a", ".mp4") else None,
        "has_audio_stream": True,
    }
    base.update(overrides)
    return MediaInfo(**base)


def _after(command: list[str], flag: str) -> str:
    return command[command.index(flag) + 1]


# -- Convenciones ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("source", "expected"),
    [("a.mp3", ".mp3"), ("a.WAV", ".wav"), ("a.m4a", ".m4a"), ("a.mp4", ".m4a"), ("a.ogg", ".m4a")],
)
def test_product_suffix_follows_the_source(source: str, expected: str) -> None:
    assert product_suffix(Path(source)) == expected


def test_can_copy_codec_matches_container() -> None:
    assert can_copy_codec("mp3", ".mp3") is True
    assert can_copy_codec("aac", ".m4a") is True
    assert can_copy_codec("pcm_s16le", ".wav") is True
    assert can_copy_codec("aac", ".mp3") is False
    assert can_copy_codec(None, ".m4a") is False


def test_concat_list_escapes_quotes_and_uses_posix_paths(tmp_path: Path) -> None:
    weird = tmp_path / "clase d'hoy.m4a"
    weird.write_bytes(b"x")
    plain = tmp_path / "otra.m4a"
    plain.write_bytes(b"x")

    listing = write_concat_list([weird, plain], tmp_path / "temp" / "concat.txt")

    lines = listing.read_text(encoding="utf-8").splitlines()
    assert lines[0] == f"file '{tmp_path.resolve().as_posix()}/clase d'\\''hoy.m4a'"
    assert lines[1] == f"file '{plain.resolve().as_posix()}'"
    assert "\\" not in lines[1]


def test_can_stream_copy_concat_requires_identical_streams(tmp_path: Path) -> None:
    a = _info(tmp_path / "a.m4a")
    assert can_stream_copy_concat([a, _info(tmp_path / "b.m4a")]) is True
    assert can_stream_copy_concat([a, _info(tmp_path / "b.mp4")]) is True  # mp4 -> .m4a
    assert can_stream_copy_concat([a, _info(tmp_path / "b.m4a", sample_rate=48_000)]) is False
    assert can_stream_copy_concat([a, _info(tmp_path / "b.m4a", channels=1)]) is False
    assert can_stream_copy_concat([a, _info(tmp_path / "b.m4a", profile="HE-AAC")]) is False
    assert can_stream_copy_concat([a, _info(tmp_path / "b.mp3")]) is False
    assert can_stream_copy_concat([_info(tmp_path / "a.ogg", codec="vorbis")]) is False
    assert can_stream_copy_concat([]) is False
    # Dos mp3 con distinto bitrate se unen con copy.
    assert can_stream_copy_concat([_info(tmp_path / "a.mp3"), _info(tmp_path / "b.mp3")]) is True


# -- cut -----------------------------------------------------------------------


def test_cut_mp3_seeks_after_the_input_and_copies(settings: Settings, tmp_path: Path) -> None:
    recorder = Recorder(settings)
    source = tmp_path / "clase.mp3"

    recorder.runner.cut(
        source,
        tmp_path / "out" / "part.mp3",
        start=600.0,
        end=1800.5,
        info=_info(source),
        metadata={"title": "Parte 1", "date": "2026-09-01T08:15:00Z"},
    )

    command = recorder.last
    assert command[:8] == [
        "ffmpeg",
        "-progress",
        "pipe:1",
        "-nostats",
        "-stats_period",
        "0.5",
        "-hide_banner",
        "-loglevel",
    ]
    assert "-nostdin" in command and "-y" in command
    assert command.index("-i") < command.index("-ss")  # busqueda de salida en mp3
    assert _after(command, "-ss") == "600.000"
    assert _after(command, "-t") == "1200.500"
    assert "-to" not in command
    assert _after(command, "-c:a") == "copy"
    assert command[command.index("-map") + 1] == "0:a:0"
    assert "-vn" in command and "-sn" in command and "-dn" in command
    assert "-metadata" in command
    assert "title=Parte 1" in command
    assert command[-1].endswith("part.mp3")


def test_cut_m4a_seeks_before_the_input_with_faststart(settings: Settings, tmp_path: Path) -> None:
    recorder = Recorder(settings)
    source = tmp_path / "clase.m4a"

    recorder.runner.cut(source, tmp_path / "part.m4a", start=0.0, end=10.0, info=_info(source))

    command = recorder.last
    assert command.index("-ss") < command.index("-i")
    assert _after(command, "-c:a") == "copy"
    assert "-avoid_negative_ts" in command
    assert _after(command, "-movflags") == "+faststart"


def test_cut_mp4_video_produces_audio_only_m4a(settings: Settings, tmp_path: Path) -> None:
    recorder = Recorder(settings)
    source = tmp_path / "clase.mp4"

    out = recorder.runner.cut(
        source, tmp_path / f"part{product_suffix(source)}", start=1.0, end=2.0, info=_info(source)
    )

    assert out.suffix == ".m4a"
    assert _after(recorder.last, "-c:a") == "copy"
    assert "-vn" in recorder.last


def test_cut_wav_reencodes_pcm_losslessly_and_exactly(settings: Settings, tmp_path: Path) -> None:
    recorder = Recorder(settings)
    source = tmp_path / "clase.wav"

    recorder.runner.cut(source, tmp_path / "part.wav", start=1.0, end=2.0, info=_info(source))

    assert _after(recorder.last, "-c:a") == "pcm_s16le"
    assert recorder.last.index("-ss") < recorder.last.index("-i")
    assert "-movflags" not in recorder.last


def test_exact_cut_reencodes_to_aac(settings: Settings, tmp_path: Path) -> None:
    recorder = Recorder(settings)
    source = tmp_path / "clase.mp3"

    recorder.runner.cut(
        source, tmp_path / "part.m4a", start=1.0, end=2.0, info=_info(source), copy=False
    )

    command = recorder.last
    assert command.index("-ss") < command.index("-i")
    assert _after(command, "-c:a") == "aac"
    assert _after(command, "-b:a") == "160k"
    assert _after(command, "-movflags") == "+faststart"


def test_incompatible_codec_forces_reencoding(settings: Settings, tmp_path: Path) -> None:
    recorder = Recorder(settings)
    source = tmp_path / "clase.mp4"

    recorder.runner.cut(
        source,
        tmp_path / "part.m4a",
        start=1.0,
        end=2.0,
        info=_info(source, codec="opus", channels=1),
    )

    assert _after(recorder.last, "-c:a") == "aac"
    assert _after(recorder.last, "-b:a") == "128k"  # mono


def test_cut_reports_progress_and_finishes_at_one(settings: Settings, tmp_path: Path) -> None:
    recorder = Recorder(
        settings,
        stdout_lines=[
            "out_time_us=N/A",
            "out_time_us=100000000",
            "out_time_ms=100000000",
            "out_time=00:03:20.000000",
            "progress=continue",
            "out_time_us=500000000",
            "progress=end",
        ],
    )
    source = tmp_path / "clase.mp3"

    recorder.runner.cut(
        source,
        tmp_path / "part.mp3",
        start=0.0,
        end=1000.0,
        info=_info(source),
        progress=recorder.progress.append,
    )

    assert recorder.progress == [0.1, 0.2, 0.5, 1.0]


def test_cut_fails_when_ffmpeg_fails(settings: Settings, tmp_path: Path) -> None:
    recorder = Recorder(
        settings, returncode=1, stderr_lines=["Invalid data", "moov atom not found"]
    )
    source = tmp_path / "clase.mp3"

    with pytest.raises(AudioProcessingError) as excinfo:
        recorder.runner.cut(source, tmp_path / "p.mp3", start=0.0, end=1.0, info=_info(source))

    assert excinfo.value.detail == "moov atom not found"


def test_cut_fails_when_the_output_is_empty(settings: Settings, tmp_path: Path) -> None:
    recorder = Recorder(settings)
    source = tmp_path / "clase.mp3"
    destination = tmp_path / "p.mp3"

    def _spawn_empty(command: list[str], **kwargs: Any) -> FakeProcess:
        destination.write_bytes(b"")
        return FakeProcess()

    recorder.runner._spawn = _spawn_empty  # type: ignore[method-assign]

    with pytest.raises(AudioProcessingError):
        recorder.runner.cut(source, destination, start=0.0, end=1.0, info=_info(source))


def test_timeout_kills_the_process(settings: Settings, tmp_path: Path) -> None:
    quick = settings.model_copy(update={"ffmpeg_timeout_seconds": 1})
    recorder = Recorder(quick, hang=True)
    source = tmp_path / "clase.mp3"

    with pytest.raises(AudioProcessingError) as excinfo:
        recorder.runner.cut(source, tmp_path / "p.mp3", start=0.0, end=1.0, info=_info(source))

    assert "tiempo" in excinfo.value.message


def test_a_failing_progress_callback_does_not_kill_the_job(
    settings: Settings, tmp_path: Path
) -> None:
    recorder = Recorder(settings, stdout_lines=["out_time_us=500000", "progress=end"])
    source = tmp_path / "clase.mp3"

    def _boom(ratio: float) -> None:
        raise RuntimeError("ui desconectada")

    out = recorder.runner.cut(
        source, tmp_path / "p.mp3", start=0.0, end=1.0, info=_info(source), progress=_boom
    )

    assert out.exists()


# -- Parser de progreso ----------------------------------------------------------


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("out_time_us=1500000", 1.5),
        ("out_time_ms=1500000", 1.5),
        ("out_time=00:01:02.500000", 62.5),
        ("out_time_us=N/A", None),
        ("out_time=N/A", None),
        ("progress=continue", None),
        ("frame=12", None),
        ("garbage", None),
        ("out_time_us=-5", 0.0),
    ],
)
def test_parse_progress_line(line: str, expected: float | None) -> None:
    assert parse_progress_line(line) == expected


# -- concat --------------------------------------------------------------------


def test_concat_copies_compatible_sources_with_the_demuxer(
    settings: Settings, tmp_path: Path
) -> None:
    recorder = Recorder(settings)
    a, b = tmp_path / "a.m4a", tmp_path / "b.m4a"
    for path in (a, b):
        path.write_bytes(b"x")

    recorder.runner.concat(
        [a, b],
        tmp_path / "out" / "union.m4a",
        infos=[_info(a), _info(b)],
        list_file=tmp_path / "temp" / "concat.txt",
    )

    command = recorder.last
    assert _after(command, "-f") == "concat"
    assert _after(command, "-safe") == "0"
    assert _after(command, "-i").endswith("concat.txt")
    assert _after(command, "-c:a") == "copy"
    assert "+faststart" in command
    assert (tmp_path / "temp" / "concat.txt").read_text(encoding="utf-8").count("file '") == 2


def test_concat_reencodes_incompatible_sources(settings: Settings, tmp_path: Path) -> None:
    recorder = Recorder(settings)
    a, b = tmp_path / "a.mp3", tmp_path / "b.m4a"

    recorder.runner.concat(
        [a, b],
        tmp_path / "union.m4a",
        infos=[_info(a, sample_rate=48_000, channels=1), _info(b, sample_rate=44_100)],
        list_file=tmp_path / "concat.txt",
    )

    command = recorder.last
    assert command.count("-i") == 2
    graph = _after(command, "-filter_complex")
    assert "aresample=48000" in graph
    assert "channel_layouts=stereo" in graph
    assert "concat=n=2:v=0:a=1[out]" in graph
    assert _after(command, "-map") == "[out]"
    assert _after(command, "-c:a") == "aac"
    assert _after(command, "-b:a") == "160k"
    assert not (tmp_path / "concat.txt").exists()


def test_concat_can_be_forced_to_reencode(settings: Settings, tmp_path: Path) -> None:
    recorder = Recorder(settings)
    a, b = tmp_path / "a.m4a", tmp_path / "b.m4a"

    recorder.runner.concat(
        [a, b],
        tmp_path / "u.m4a",
        infos=[_info(a), _info(b)],
        list_file=tmp_path / "c.txt",
        copy=False,
    )

    assert "-filter_complex" in recorder.last


# -- keep_ranges -------------------------------------------------------------------


def test_keep_ranges_with_copy_cuts_each_part_and_concatenates(
    settings: Settings, tmp_path: Path
) -> None:
    recorder = Recorder(settings, stdout_lines=["progress=end"])
    source = tmp_path / "clase.mp3"

    recorder.runner.keep_ranges(
        source,
        tmp_path / "out" / "recorte.mp3",
        [(0.0, 100.0), (200.0, 300.0), (400.0, 450.0)],
        info=_info(source),
        workdir=tmp_path / "work",
        progress=recorder.progress.append,
    )

    assert len(recorder.commands) == 4  # tres cortes + una union
    for command in recorder.commands[:3]:
        assert _after(command, "-c:a") == "copy"
    assert _after(recorder.commands[3], "-f") == "concat"
    assert recorder.commands[3][-1].endswith("recorte.mp3")
    assert recorder.progress == sorted(recorder.progress)
    assert recorder.progress[-1] == 1.0
    assert (tmp_path / "work" / "part00.mp3").exists()


def test_keep_ranges_single_range_is_a_plain_cut(settings: Settings, tmp_path: Path) -> None:
    recorder = Recorder(settings)
    source = tmp_path / "clase.mp3"

    recorder.runner.keep_ranges(
        source, tmp_path / "r.mp3", [(10.0, 20.0)], info=_info(source), workdir=tmp_path / "w"
    )

    assert len(recorder.commands) == 1
    assert _after(recorder.last, "-t") == "10.000"


def test_keep_ranges_exact_uses_one_atrim_pass(settings: Settings, tmp_path: Path) -> None:
    recorder = Recorder(settings)
    source = tmp_path / "clase.mp3"

    recorder.runner.keep_ranges(
        source,
        tmp_path / "r.m4a",
        [(0.0, 10.0), (20.0, 30.0)],
        info=_info(source),
        copy=False,
        workdir=tmp_path / "w",
    )

    assert len(recorder.commands) == 1
    graph = _after(recorder.last, "-filter_complex")
    assert "atrim=start=0.000:end=10.000,asetpts=PTS-STARTPTS[p0]" in graph
    assert "[p0][p1]concat=n=2:v=0:a=1[out]" in graph
    assert _after(recorder.last, "-c:a") == "aac"


# -- enhance --------------------------------------------------------------------


def test_enhance_filter_chain_order() -> None:
    filters = build_enhance_filters(
        normalize=True, denoise=True, highpass=True, remove_silence=True, sample_rate=44_100
    )

    assert filters == [
        "highpass=f=80:poles=2",
        "afftdn=nr=12:nf=-50:tn=1",
        "loudnorm=I=-16:TP=-1.5:LRA=11",
        "aresample=44100",
        "silenceremove=start_periods=0:stop_periods=-1:stop_duration=1"
        ":stop_threshold=-45dB:stop_silence=0.5:detection=rms:window=0.05",
    ]
    assert (
        build_enhance_filters(
            normalize=False, denoise=False, highpass=False, remove_silence=False, sample_rate=1
        )
        == []
    )
    only_norm = build_enhance_filters(
        normalize=True, denoise=False, highpass=False, remove_silence=False, sample_rate=48_000
    )
    assert only_norm == ["loudnorm=I=-16:TP=-1.5:LRA=11", "aresample=48000"]


def test_enhance_command_for_mono_uses_dual_mono(settings: Settings, tmp_path: Path) -> None:
    recorder = Recorder(settings)
    source = tmp_path / "clase.mp3"

    recorder.runner.enhance(
        source, tmp_path / "mejor.m4a", info=_info(source, channels=1, sample_rate=22_050)
    )

    command = recorder.last
    chain = _after(command, "-af")
    assert "loudnorm=I=-16:TP=-1.5:LRA=11:dual_mono=true" in chain
    assert "aresample=22050" in chain
    assert "silenceremove" not in chain
    assert _after(command, "-ac") == "1"
    assert _after(command, "-ar") == "22050"
    assert _after(command, "-b:a") == "128k"
    assert "+faststart" in command


def test_enhance_command_for_stereo_with_silence_removal(
    settings: Settings, tmp_path: Path
) -> None:
    recorder = Recorder(settings)
    source = tmp_path / "clase.m4a"

    recorder.runner.enhance(
        source,
        tmp_path / "mejor.m4a",
        info=_info(source, sample_rate=96_000),
        denoise=False,
        remove_silence=True,
    )

    chain = _after(recorder.last, "-af")
    assert "afftdn" not in chain
    assert "dual_mono" not in chain
    assert chain.endswith("window=0.05")
    assert _after(recorder.last, "-ar") == "48000"  # nunca por encima de 48 kHz
    assert _after(recorder.last, "-b:a") == "160k"


# -- transcode_stream ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("fmt", "expected"),
    [
        ("mp3", ["-c:a", "libmp3lame", "-write_xing", "0", "-f", "mp3"]),
        ("wav", ["-c:a", "pcm_s16le", "-f", "wav"]),
        ("ogg", ["-c:a", "libopus", "-application", "audio", "-f", "ogg"]),
        ("m4a", ["-c:a", "aac", "-frag_duration", "1000000", "-f", "mp4"]),
    ],
)
def test_transcode_stream_commands(
    settings: Settings, tmp_path: Path, fmt: str, expected: list[str]
) -> None:
    recorder = Recorder(settings)

    recorder.runner.transcode_stream(tmp_path / "clase.mp3", fmt)

    command = recorder.last
    assert command[-1] == "pipe:1"
    assert "-progress" not in command
    for token in expected:
        assert token in command
    if fmt == "m4a":
        assert "+empty_moov+default_base_moof" in _after(command, "-movflags")


def test_transcode_stream_rejects_unknown_formats(settings: Settings, tmp_path: Path) -> None:
    recorder = Recorder(settings)

    with pytest.raises(AudioProcessingError):
        recorder.runner.transcode_stream(tmp_path / "clase.mp3", "flac")


def test_transcode_stream_uses_the_requested_bitrate(settings: Settings, tmp_path: Path) -> None:
    recorder = Recorder(settings)

    recorder.runner.transcode_stream(tmp_path / "clase.mp3", "mp3", bitrate="192k")

    assert _after(recorder.last, "-b:a") == "192k"


# -- waveform ----------------------------------------------------------------------


def test_waveform_from_pcm_reduces_peaks_per_bucket() -> None:
    import numpy as np

    samples = np.zeros(4000 * 2, dtype="<i2")  # dos segundos a 4 kHz
    samples[0:4000] = 16384  # primer segundo: mitad de escala
    samples[4000:] = -32768  # segundo: silencio... no, maximo negativo

    waveform = waveform_from_pcm(samples.tobytes(), buckets=4, sample_rate=4000)

    assert waveform.buckets == 4
    assert waveform.duration == 2.0
    assert waveform.peaks == [0.5, 0.5, 1.0, 1.0]


def test_waveform_from_short_pcm_never_exceeds_the_samples() -> None:
    import numpy as np

    samples = np.array([100, -200, 300], dtype="<i2")

    waveform = waveform_from_pcm(samples.tobytes() + b"\x01", buckets=10, sample_rate=4000)

    assert waveform.buckets == 3
    assert len(waveform.peaks) == 3
    assert waveform_from_pcm(b"", buckets=10, sample_rate=4000).peaks == []


def test_waveform_command_decodes_to_mono_pcm(settings: Settings, tmp_path: Path) -> None:
    runner = FFmpegRunner(settings)
    captured: list[list[str]] = []

    def _run_bytes(command: list[str], **kwargs: Any) -> bytes:
        captured.append(command)
        return b"\x00\x40" * 8000

    runner._run_bytes = _run_bytes  # type: ignore[method-assign]
    runner.ensure_available = lambda: None  # type: ignore[method-assign]

    waveform = runner.waveform(tmp_path / "clase.mp3", buckets=2)

    command = captured[0]
    assert _after(command, "-ac") == "1"
    assert _after(command, "-ar") == "4000"
    assert _after(command, "-f") == "s16le"
    assert command[-1] == "pipe:1"
    assert waveform.duration == 2.0
    assert waveform.peaks == [0.5, 0.5]


def test_progress_thread_safety_smoke(settings: Settings, tmp_path: Path) -> None:
    """El progreso se lee en un hilo aparte: no debe bloquear el `wait`."""
    lines = [f"out_time_us={i * 1_000_000}" for i in range(1, 60)] + ["progress=end"]
    recorder = Recorder(settings, stdout_lines=lines)
    source = tmp_path / "clase.mp3"
    seen: list[float] = []
    lock = threading.Lock()

    def _collect(ratio: float) -> None:
        with lock:
            seen.append(ratio)

    recorder.runner.cut(
        source, tmp_path / "p.mp3", start=0.0, end=60.0, info=_info(source), progress=_collect
    )

    assert seen == sorted(seen)
    assert seen[-1] == 1.0
    assert all(b - a >= 0.01 - 1e-9 for a, b in pairwise(seen))
