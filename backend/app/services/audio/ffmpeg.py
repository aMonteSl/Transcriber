"""Envoltorio sobre los binarios de FFmpeg/ffprobe.

Es el UNICO sitio de la aplicacion donde se ejecutan procesos de FFmpeg.
Ninguna ruta de API ni servicio superior debe invocar `subprocess` con ffmpeg.

Convenciones de todos los comandos:

- prefijo `-hide_banner -loglevel error -nostdin -y` y `stdin=DEVNULL`;
- solo la primera pista de audio: `-map 0:a:0 -vn -sn -dn`;
- progreso real con `-progress pipe:1` (la salida va siempre a un archivo);
- el sufijo del producto sigue al de la fuente (`.mp4` -> `.m4a`), salvo
  cuando hay que recodificar, que siempre es AAC en `.m4a`.

Los cortes con `-c:a copy` son precisos al frame (mp3 ~26 ms, AAC ~21 ms; wav
exacto). En mp3 el `-ss` va **despues** de `-i`: un VBR con tabla de 100
entradas puede desviarse segundos con la busqueda de entrada.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import threading
from collections import deque
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from app.core.config import Settings
from app.core.exceptions import AudioProcessingError, FFmpegNotAvailableError
from app.core.logging import get_logger
from app.models.media import MediaInfo, Waveform

logger = get_logger(__name__)

#: Callback de progreso: fraccion 0-1 del trabajo (se emite en pasos >= 1 %).
FFmpegProgress = Callable[[float], None]

_COMMON_FLAGS: tuple[str, ...] = ("-hide_banner", "-loglevel", "error", "-nostdin", "-y")
_AUDIO_ONLY: tuple[str, ...] = ("-map", "0:a:0", "-vn", "-sn", "-dn")
_FASTSTART: tuple[str, ...] = ("-movflags", "+faststart")

#: Sufijo del producto segun el de la fuente (copy conserva el contenedor).
_PRODUCT_SUFFIX: dict[str, str] = {".mp3": ".mp3", ".wav": ".wav", ".m4a": ".m4a", ".mp4": ".m4a"}
#: Codecs que cada contenedor de salida admite sin recodificar.
_COPYABLE_CODECS: dict[str, tuple[str, ...]] = {
    ".mp3": ("mp3",),
    ".wav": ("pcm_s16le", "pcm_s24le", "pcm_s32le", "pcm_f32le", "pcm_u8", "pcm_s16be"),
    ".m4a": ("aac", "alac"),
}
#: Formatos de descarga: sufijo, tipo MIME y opciones del codificador.
STREAM_FORMATS: dict[str, tuple[str, str]] = {
    "mp3": (".mp3", "audio/mpeg"),
    "wav": (".wav", "audio/wav"),
    "ogg": (".ogg", "audio/ogg"),
    "m4a": (".m4a", "audio/mp4"),
}
WAVEFORM_SAMPLE_RATE = 4000


def product_suffix(source: Path | str) -> str:
    """Sufijo con el que se guarda un producto cortado sin recodificar."""
    suffix = Path(str(source)).suffix.lower()
    return _PRODUCT_SUFFIX.get(suffix, ".m4a")


def can_copy_codec(codec: str | None, suffix: str) -> bool:
    """El codec de la fuente cabe tal cual en el contenedor `suffix`."""
    return bool(codec) and codec in _COPYABLE_CODECS.get(suffix.lower(), ())


def can_stream_copy_concat(infos: Sequence[MediaInfo]) -> bool:
    """Varias grabaciones se pueden unir sin recodificar.

    Mismo codec, misma frecuencia, mismos canales, mismo contenedor y, en AAC,
    mismo perfil. Dos mp3 con distinto bitrate si se pueden (el muxer reescribe
    la cabecera Xing al final).
    """
    if not infos:
        return False
    first = infos[0]
    suffix = product_suffix(first.path)
    if not can_copy_codec(first.codec, suffix):
        return False
    for info in infos[1:]:
        if (
            info.codec != first.codec
            or info.sample_rate != first.sample_rate
            or info.channels != first.channels
            or product_suffix(info.path) != suffix
            or (first.codec == "aac" and info.profile != first.profile)
        ):
            return False
    return True


def write_concat_list(sources: Sequence[Path], list_file: Path) -> Path:
    """Lista para el demuxer `concat`: una linea `file '<ruta posix>'` por parte."""
    lines = []
    for source in sources:
        escaped = source.resolve().as_posix().replace("'", "'\\''")
        lines.append(f"file '{escaped}'")
    list_file.parent.mkdir(parents=True, exist_ok=True)
    list_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return list_file


def build_enhance_filters(
    *,
    normalize: bool,
    denoise: bool,
    highpass: bool,
    remove_silence: bool,
    sample_rate: int,
) -> list[str]:
    """Cadena de filtros de mejora, en el orden correcto y solo los activados.

    Paso alto (quita el retumbe antes de estimar ruido y sonoridad) -> reduccion
    de ruido (antes de normalizar, para no subir el suelo de ruido) ->
    normalizacion de sonoridad (`loudnorm` emite 192 kHz: `aresample`
    obligatorio detras) -> supresion de silencios al final, sobre senal ya
    normalizada (umbral predecible). `silenceremove` copia el primer segundo de
    cada silencio y conserva medio segundo mas: las pausas largas quedan en
    ~1,5 s en vez de desaparecer (una clase sin pausas suena atropellada).
    """
    filters: list[str] = []
    if highpass:
        filters.append("highpass=f=80:poles=2")
    if denoise:
        filters.append("afftdn=nr=12:nf=-50:tn=1")
    if normalize:
        filters.append("loudnorm=I=-16:TP=-1.5:LRA=11")
        filters.append(f"aresample={sample_rate}")
    if remove_silence:
        filters.append(
            "silenceremove=start_periods=0:stop_periods=-1:stop_duration=1"
            ":stop_threshold=-45dB:stop_silence=0.5:detection=rms:window=0.05"
        )
    return filters


def metadata_args(metadata: dict[str, str] | None) -> list[str]:
    """`-metadata clave=valor` por cada entrada (titulo, fecha de la clase...)."""
    args: list[str] = []
    for key, value in (metadata or {}).items():
        if value:
            args.extend(["-metadata", f"{key}={value}"])
    return args


def parse_progress_line(line: str) -> float | None:
    """Segundos ya procesados a partir de una linea de `-progress` (o None).

    Acepta `out_time_us` (microsegundos), `out_time_ms` (tambien microsegundos,
    pese al nombre) y `out_time=HH:MM:SS.ffffff`; ignora `N/A`.
    """
    key, sep, value = line.strip().partition("=")
    if not sep:
        return None
    value = value.strip()
    if not value or value == "N/A":
        return None
    try:
        if key in ("out_time_us", "out_time_ms"):
            return max(0.0, int(value) / 1_000_000)
        if key == "out_time":
            hours, minutes, seconds = value.split(":")
            return max(0.0, int(hours) * 3600 + int(minutes) * 60 + float(seconds))
    except ValueError:
        return None
    return None


class FFmpegRunner:
    """Ejecuta ffmpeg/ffprobe de forma controlada."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._ffmpeg = settings.ffmpeg_binary
        self._ffprobe = settings.ffprobe_binary
        self._timeout = settings.ffmpeg_timeout_seconds

    # -- Disponibilidad -----------------------------------------------------

    def is_available(self) -> bool:
        """True si tanto ffmpeg como ffprobe se encuentran en el PATH."""
        return shutil.which(self._ffmpeg) is not None and shutil.which(self._ffprobe) is not None

    def ensure_available(self) -> None:
        """Lanza `FFmpegNotAvailableError` si FFmpeg no esta instalado."""
        missing = [
            binary for binary in (self._ffmpeg, self._ffprobe) if shutil.which(binary) is None
        ]
        if missing:
            raise FFmpegNotAvailableError(
                "FFmpeg no esta disponible en el sistema.",
                detail=(
                    f"No se ha encontrado en el PATH: {', '.join(missing)}. "
                    "Instala FFmpeg (winget install Gyan.FFmpeg) y comprueba "
                    "que 'ffmpeg -version' funciona en una terminal nueva."
                ),
            )

    def version(self) -> str | None:
        """Primera linea de `ffmpeg -version`, o None si no esta disponible."""
        if shutil.which(self._ffmpeg) is None:
            return None
        try:
            result = self._run([self._ffmpeg, "-version"], timeout=30)
        except AudioProcessingError:
            return None
        return result.stdout.splitlines()[0].strip() if result.stdout else None

    # -- Inspeccion ---------------------------------------------------------

    def probe(self, path: Path) -> MediaInfo:
        """Devuelve la informacion tecnica del archivo usando ffprobe."""
        self.ensure_available()
        result = self._run(
            [
                self._ffprobe,
                "-v",
                "error",
                "-print_format",
                "json",
                "-show_format",
                "-show_streams",
                str(path),
            ]
        )
        try:
            payload = json.loads(result.stdout)
        except json.JSONDecodeError as exc:  # pragma: no cover - salida corrupta
            raise AudioProcessingError(
                "ffprobe devolvio una salida no valida.", detail=str(exc)
            ) from exc

        return self._build_media_info(path, payload)

    # -- Conversion ---------------------------------------------------------

    def convert_to_wav(
        self,
        source: Path,
        destination: Path,
        *,
        sample_rate: int,
        channels: int,
    ) -> Path:
        """Extrae y normaliza el audio a WAV PCM 16 bits mono/16 kHz.

        Es el formato que espera Whisper; hacerlo aqui evita que el motor tenga
        que remuestrear internamente y funciona igual con `.mp4` que con `.m4a`.
        """
        self.ensure_available()
        destination.parent.mkdir(parents=True, exist_ok=True)
        command = [
            self._ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(source),
            "-vn",
            "-ac",
            str(channels),
            "-ar",
            str(sample_rate),
            "-acodec",
            "pcm_s16le",
            str(destination),
        ]
        logger.info("Normalizando audio: %s -> %s", source.name, destination.name)
        self._run(command)
        if not destination.exists() or destination.stat().st_size == 0:
            raise AudioProcessingError(
                "FFmpeg no genero audio utilizable.",
                detail=f"Archivo de salida vacio: {destination}",
            )
        return destination

    # -- Operaciones de audio (productos nuevos; la fuente nunca se toca) ----

    def cut(
        self,
        source: Path,
        destination: Path,
        *,
        start: float,
        end: float,
        info: MediaInfo,
        copy: bool = True,
        metadata: dict[str, str] | None = None,
        progress: FFmpegProgress | None = None,
    ) -> Path:
        """Extrae `[start, end]` de `source` en `destination`.

        Con `copy` (y un codec compatible con el contenedor de salida) no se
        recodifica: preciso al frame y en segundos. Si no, corte exacto a AAC.
        """
        self.ensure_available()
        destination.parent.mkdir(parents=True, exist_ok=True)
        duration = max(0.0, end - start)
        suffix = destination.suffix.lower()
        command = [self._ffmpeg, *_COMMON_FLAGS]
        if copy and can_copy_codec(info.codec, suffix):
            if suffix == ".mp3":
                # Busqueda de salida: exacta a +-1 frame aunque el TOC sea aproximado.
                command += ["-i", str(source), "-ss", f"{start:.3f}", "-t", f"{duration:.3f}"]
                command += [*_AUDIO_ONLY, "-c:a", "copy"]
            elif suffix == ".wav":
                # PCM: recodificar es sin perdida y exacto a la muestra (el copy
                # de wav corta por paquetes del demuxer, ~0,1 s).
                command += ["-ss", f"{start:.3f}", "-i", str(source), "-t", f"{duration:.3f}"]
                command += [*_AUDIO_ONLY, "-c:a", info.codec or "pcm_s16le"]
            else:
                command += ["-ss", f"{start:.3f}", "-i", str(source), "-t", f"{duration:.3f}"]
                command += [*_AUDIO_ONLY, "-c:a", "copy", "-avoid_negative_ts", "make_zero"]
                if suffix == ".m4a":
                    command += list(_FASTSTART)
        else:
            command += ["-ss", f"{start:.3f}", "-i", str(source), "-t", f"{duration:.3f}"]
            command += [*_AUDIO_ONLY, *self._aac_args(info.channels), *_FASTSTART]
        command += ["-map_metadata", "0", *metadata_args(metadata), str(destination)]
        logger.info("Cortando %s [%.3f - %.3f] -> %s", source.name, start, end, destination.name)
        self._run_with_progress(command, expected_seconds=duration, on_progress=progress)
        return self._check_output(destination)

    def concat(
        self,
        sources: Sequence[Path],
        destination: Path,
        *,
        infos: Sequence[MediaInfo],
        list_file: Path,
        copy: bool = True,
        metadata: dict[str, str] | None = None,
        progress: FFmpegProgress | None = None,
    ) -> Path:
        """Une varias grabaciones en `destination`.

        Con `copy` (fuentes compatibles) usa el demuxer `concat` sin
        recodificar; si no, recodifica a AAC igualando frecuencia y canales.
        """
        self.ensure_available()
        destination.parent.mkdir(parents=True, exist_ok=True)
        expected = sum(info.duration_seconds for info in infos)
        command = [self._ffmpeg, *_COMMON_FLAGS]
        if copy and can_stream_copy_concat(infos):
            write_concat_list(sources, list_file)
            command += ["-f", "concat", "-safe", "0", "-i", str(list_file)]
            command += [*_AUDIO_ONLY, "-c:a", "copy"]
            if destination.suffix.lower() == ".m4a":
                command += list(_FASTSTART)
        else:
            sample_rate = min(48_000, max((info.sample_rate or 16_000) for info in infos))
            channels = 2 if any((info.channels or 1) >= 2 for info in infos) else 1
            layout = "stereo" if channels == 2 else "mono"
            for source in sources:
                command += ["-i", str(source)]
            chains = [
                f"[{index}:a:0]aresample={sample_rate},aformat=channel_layouts={layout}[a{index}]"
                for index in range(len(sources))
            ]
            inputs = "".join(f"[a{index}]" for index in range(len(sources)))
            graph = ";".join([*chains, f"{inputs}concat=n={len(sources)}:v=0:a=1[out]"])
            command += ["-filter_complex", graph, "-map", "[out]"]
            command += [*self._aac_args(channels), *_FASTSTART]
        command += [*metadata_args(metadata), str(destination)]
        logger.info("Uniendo %d grabaciones -> %s", len(sources), destination.name)
        self._run_with_progress(command, expected_seconds=expected, on_progress=progress)
        return self._check_output(destination)

    def keep_ranges(
        self,
        source: Path,
        destination: Path,
        ranges: Sequence[tuple[float, float]],
        *,
        info: MediaInfo,
        copy: bool = True,
        workdir: Path,
        metadata: dict[str, str] | None = None,
        progress: FFmpegProgress | None = None,
    ) -> Path:
        """Conserva solo `ranges` de `source` (recortar tramos).

        Con `copy`: un corte por tramo (sin perdida) y una union sin
        recodificar. Sin `copy`: una sola pasada exacta con `atrim` a AAC.
        """
        self.ensure_available()
        if len(ranges) == 1:
            (start, end) = ranges[0]
            return self.cut(
                source,
                destination,
                start=start,
                end=end,
                info=info,
                copy=copy,
                metadata=metadata,
                progress=progress,
            )
        total = sum(end - start for start, end in ranges) or 1.0
        if copy and can_copy_codec(info.codec, destination.suffix.lower()):
            workdir.mkdir(parents=True, exist_ok=True)
            parts: list[Path] = []
            done = 0.0
            for index, (start, end) in enumerate(ranges):
                part = workdir / f"part{index:02d}{destination.suffix.lower()}"
                length = end - start
                base = done

                def _part_progress(
                    ratio: float, base: float = base, length: float = length
                ) -> None:
                    if progress is not None:
                        progress(min(1.0, (base + ratio * length) / total) * 0.9)

                self.cut(source, part, start=start, end=end, info=info, progress=_part_progress)
                parts.append(part)
                done += length
            part_infos = [
                info.model_copy(update={"path": part, "duration_seconds": end - start})
                for part, (start, end) in zip(parts, ranges, strict=True)
            ]
            self.concat(
                parts,
                destination,
                infos=part_infos,
                list_file=workdir / "concat.txt",
                copy=True,
                metadata=metadata,
                progress=(lambda ratio: progress(0.9 + 0.1 * ratio)) if progress else None,
            )
            return destination

        destination.parent.mkdir(parents=True, exist_ok=True)
        chains = [
            f"[0:a:0]atrim=start={start:.3f}:end={end:.3f},asetpts=PTS-STARTPTS[p{index}]"
            for index, (start, end) in enumerate(ranges)
        ]
        inputs = "".join(f"[p{index}]" for index in range(len(ranges)))
        graph = ";".join([*chains, f"{inputs}concat=n={len(ranges)}:v=0:a=1[out]"])
        command = [self._ffmpeg, *_COMMON_FLAGS, "-i", str(source)]
        command += ["-filter_complex", graph, "-map", "[out]", "-vn", "-sn", "-dn"]
        command += [*self._aac_args(info.channels), *_FASTSTART]
        command += ["-map_metadata", "0", *metadata_args(metadata), str(destination)]
        logger.info(
            "Recortando %s (%d tramos, exacto) -> %s", source.name, len(ranges), destination.name
        )
        self._run_with_progress(command, expected_seconds=total, on_progress=progress)
        return self._check_output(destination)

    def enhance(
        self,
        source: Path,
        destination: Path,
        *,
        info: MediaInfo,
        normalize: bool = True,
        denoise: bool = True,
        highpass: bool = True,
        remove_silence: bool = False,
        metadata: dict[str, str] | None = None,
        progress: FFmpegProgress | None = None,
    ) -> Path:
        """Mejora el sonido (paso alto, ruido, sonoridad, silencios) a AAC `.m4a`."""
        self.ensure_available()
        destination.parent.mkdir(parents=True, exist_ok=True)
        channels = 2 if (info.channels or 1) >= 2 else 1
        sample_rate = min(48_000, info.sample_rate or 44_100)
        filters = build_enhance_filters(
            normalize=normalize,
            denoise=denoise,
            highpass=highpass,
            remove_silence=remove_silence,
            sample_rate=sample_rate,
        )
        if normalize and channels == 1:
            filters = [f + ":dual_mono=true" if f.startswith("loudnorm=") else f for f in filters]
        command = [self._ffmpeg, *_COMMON_FLAGS, "-i", str(source), *_AUDIO_ONLY]
        if filters:
            command += ["-af", ",".join(filters)]
        command += ["-ac", str(channels), "-ar", str(sample_rate)]
        command += [*self._aac_args(channels), *_FASTSTART]
        command += ["-map_metadata", "0", *metadata_args(metadata), str(destination)]
        logger.info(
            "Mejorando %s (%s) -> %s",
            source.name,
            ", ".join(filters) or "sin filtros",
            destination.name,
        )
        self._run_with_progress(
            command, expected_seconds=info.duration_seconds, on_progress=progress
        )
        return self._check_output(destination)

    # -- Descarga en streaming ------------------------------------------------

    def transcode_stream(
        self, source: Path, fmt: str, *, bitrate: str | None = None
    ) -> subprocess.Popen[bytes]:
        """Arranca FFmpeg convirtiendo `source` a `fmt` sobre `stdout` (`pipe:1`)."""
        self.ensure_available()
        if fmt not in STREAM_FORMATS:
            raise AudioProcessingError(
                f"Formato de descarga no admitido: '{fmt}'.",
                detail=f"Formatos: {', '.join(STREAM_FORMATS)}.",
            )
        command = [self._ffmpeg, *_COMMON_FLAGS, "-i", str(source), *_AUDIO_ONLY]
        if fmt == "mp3":
            command += ["-c:a", "libmp3lame", "-b:a", bitrate or "128k"]
            command += ["-write_xing", "0", "-id3v2_version", "3", "-f", "mp3"]
        elif fmt == "wav":
            command += ["-c:a", "pcm_s16le", "-f", "wav"]
        elif fmt == "ogg":
            command += ["-c:a", "libopus", "-b:a", bitrate or "64k", "-vbr", "on"]
            command += ["-application", "audio", "-f", "ogg"]
        else:  # m4a: mp4 fragmentado, reproducible sin `moov` al final
            command += ["-c:a", "aac", "-b:a", bitrate or "160k"]
            command += ["-movflags", "+empty_moov+default_base_moof", "-frag_duration", "1000000"]
            command += ["-f", "mp4"]
        command.append("pipe:1")
        logger.info("Descarga de %s como %s", source.name, fmt)
        return self._spawn(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            stdin=subprocess.DEVNULL,
        )

    # -- Forma de onda ------------------------------------------------------

    def waveform(self, source: Path, *, buckets: int) -> Waveform:
        """Picos normalizados (0-1) por cubo: decodifica a 4 kHz mono PCM en memoria.

        4 kHz porque el coste lo domina la decodificacion (segundos para 2 h)
        y 2 kHz borraria las sibilantes. Unos 57 MB de PCM para dos horas.
        """
        self.ensure_available()
        command = [self._ffmpeg, *_COMMON_FLAGS, "-i", str(source), *_AUDIO_ONLY]
        command += ["-ac", "1", "-ar", str(WAVEFORM_SAMPLE_RATE)]
        command += ["-c:a", "pcm_s16le", "-f", "s16le", "pipe:1"]
        pcm = self._run_bytes(command)
        return waveform_from_pcm(pcm, buckets=buckets, sample_rate=WAVEFORM_SAMPLE_RATE)

    # -- Internos -----------------------------------------------------------

    @staticmethod
    def _aac_args(channels: int | None) -> list[str]:
        bitrate = "128k" if (channels or 1) < 2 else "160k"
        return ["-c:a", "aac", "-b:a", bitrate]

    @staticmethod
    def _check_output(destination: Path) -> Path:
        if not destination.exists() or destination.stat().st_size == 0:
            raise AudioProcessingError(
                "FFmpeg no genero audio utilizable.",
                detail=f"Archivo de salida vacio: {destination}",
            )
        return destination

    def _spawn(self, command: list[str], **kwargs: Any) -> subprocess.Popen[Any]:
        """Unico punto que arranca procesos (los tests lo sustituyen)."""
        try:
            return subprocess.Popen(command, **kwargs)
        except FileNotFoundError as exc:
            raise FFmpegNotAvailableError(
                "No se ha encontrado el binario de FFmpeg.", detail=str(exc)
            ) from exc

    def _run_with_progress(
        self,
        command: list[str],
        *,
        expected_seconds: float,
        on_progress: FFmpegProgress | None = None,
        timeout: int | None = None,
    ) -> None:
        """Ejecuta FFmpeg leyendo `-progress pipe:1` y traduciendolo a un ratio 0-1.

        `stderr` se drena en un hilo daemon (las tuberias de Windows son
        pequenas). Un fallo del callback se registra y no mata el proceso.
        """
        full = [command[0], "-progress", "pipe:1", "-nostats", "-stats_period", "0.5"]
        full += command[1:]
        process = self._spawn(
            full,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            stdin=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
        stderr_tail: deque[str] = deque(maxlen=50)
        state = {"last": 0.0}

        def _drain_stderr() -> None:
            assert process.stderr is not None
            try:
                for line in process.stderr:
                    text = line.strip()
                    if text:
                        stderr_tail.append(text)
            except (OSError, ValueError):  # pragma: no cover - tuberia cerrada
                pass

        def _read_progress() -> None:
            assert process.stdout is not None
            try:
                for line in process.stdout:
                    ratio: float | None = None
                    seconds = parse_progress_line(line)
                    if seconds is not None and expected_seconds > 0:
                        ratio = min(1.0, seconds / expected_seconds)
                    elif line.strip() == "progress=end":
                        ratio = 1.0
                    if ratio is None or (ratio < state["last"] + 0.01 and ratio < 1.0):
                        continue
                    if ratio <= state["last"]:
                        continue
                    state["last"] = ratio
                    if on_progress is not None:
                        try:
                            on_progress(ratio)
                        except Exception:  # pragma: no cover - defensivo
                            logger.warning(
                                "Fallo al notificar el progreso de FFmpeg", exc_info=True
                            )
            except (OSError, ValueError):  # pragma: no cover - tuberia cerrada
                pass

        threads = [
            threading.Thread(target=_drain_stderr, daemon=True),
            threading.Thread(target=_read_progress, daemon=True),
        ]
        for thread in threads:
            thread.start()
        try:
            returncode = process.wait(timeout=timeout or self._timeout)
        except subprocess.TimeoutExpired as exc:
            process.kill()
            process.wait()
            raise AudioProcessingError(
                "FFmpeg excedio el tiempo maximo de ejecucion.",
                detail=f"Timeout tras {exc.timeout} s.",
            ) from exc
        for thread in threads:
            thread.join(timeout=5)
        if returncode != 0:
            raise AudioProcessingError(
                "FFmpeg fallo al procesar el archivo.",
                detail=stderr_tail[-1] if stderr_tail else f"Codigo de salida {returncode}.",
            )
        if on_progress is not None and state["last"] < 1.0:
            try:
                on_progress(1.0)
            except Exception:  # pragma: no cover - defensivo
                logger.warning("Fallo al notificar el progreso de FFmpeg", exc_info=True)

    def _run_bytes(self, command: list[str], *, timeout: int | None = None) -> bytes:
        """Ejecuta un comando y devuelve su `stdout` binario."""
        try:
            result = subprocess.run(
                command,
                capture_output=True,
                check=True,
                stdin=subprocess.DEVNULL,
                timeout=timeout or self._timeout,
            )
        except FileNotFoundError as exc:
            raise FFmpegNotAvailableError(
                "No se ha encontrado el binario de FFmpeg.", detail=str(exc)
            ) from exc
        except subprocess.TimeoutExpired as exc:
            raise AudioProcessingError(
                "FFmpeg excedio el tiempo maximo de ejecucion.",
                detail=f"Timeout tras {exc.timeout} s.",
            ) from exc
        except subprocess.CalledProcessError as exc:
            stderr = (exc.stderr or b"").decode("utf-8", errors="replace").strip().splitlines()
            raise AudioProcessingError(
                "FFmpeg fallo al procesar el archivo.",
                detail=stderr[-1] if stderr else f"Codigo de salida {exc.returncode}.",
            ) from exc
        return result.stdout

    def _run(
        self, command: list[str], *, timeout: int | None = None
    ) -> subprocess.CompletedProcess[str]:
        try:
            return subprocess.run(
                command,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=True,
                stdin=subprocess.DEVNULL,
                timeout=timeout or self._timeout,
            )
        except FileNotFoundError as exc:
            raise FFmpegNotAvailableError(
                "No se ha encontrado el binario de FFmpeg.", detail=str(exc)
            ) from exc
        except subprocess.TimeoutExpired as exc:
            raise AudioProcessingError(
                "FFmpeg excedio el tiempo maximo de ejecucion.",
                detail=f"Timeout tras {exc.timeout} s.",
            ) from exc
        except subprocess.CalledProcessError as exc:
            stderr = (exc.stderr or "").strip().splitlines()
            raise AudioProcessingError(
                "FFmpeg fallo al procesar el archivo.",
                detail=stderr[-1] if stderr else f"Codigo de salida {exc.returncode}.",
            ) from exc

    @staticmethod
    def _build_media_info(path: Path, payload: dict) -> MediaInfo:
        fmt = payload.get("format", {})
        streams = payload.get("streams", [])
        audio_streams = [s for s in streams if s.get("codec_type") == "audio"]
        audio = audio_streams[0] if audio_streams else None

        duration = _to_float(fmt.get("duration")) or (
            _to_float(audio.get("duration")) if audio else None
        )

        return MediaInfo(
            path=path,
            duration_seconds=duration or 0.0,
            sample_rate=_to_int(audio.get("sample_rate")) if audio else None,
            channels=_to_int(audio.get("channels")) if audio else None,
            codec=audio.get("codec_name") if audio else None,
            profile=str(audio["profile"]) if audio and audio.get("profile") else None,
            format_name=fmt.get("format_name"),
            size_bytes=_to_int(fmt.get("size")) or (path.stat().st_size if path.exists() else 0),
            has_audio_stream=audio is not None,
            tags=_collect_tags(fmt, audio),
        )


def _collect_tags(fmt: dict, audio: dict | None) -> dict[str, str]:
    """Metadatos de la pista de audio y del contenedor, con claves en minusculas.

    Los del contenedor ganan: son los que escribe la aplicacion de grabacion
    (Voice Memos, un movil, OBS...) y por tanto los mas fiables.
    """
    merged: dict[str, str] = {}
    for source in ((audio or {}).get("tags"), fmt.get("tags")):
        if isinstance(source, dict):
            merged.update({str(key).lower(): str(value) for key, value in source.items()})
    return merged


def _to_float(value: object) -> float | None:
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def _to_int(value: object) -> int | None:
    try:
        return int(float(value))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def waveform_from_pcm(pcm: bytes, *, buckets: int, sample_rate: int) -> Waveform:
    """Picos por cubo a partir de PCM s16le mono (funcion pura, con numpy)."""
    import numpy as np

    samples = np.frombuffer(pcm[: len(pcm) - (len(pcm) % 2)], dtype="<i2")
    count = int(samples.size)
    duration = count / sample_rate if sample_rate else 0.0
    if count == 0:
        return Waveform(buckets=buckets, duration=0.0, sample_rate=sample_rate, peaks=[])
    # abs en int32: abs(-32768) desborda en int16.
    magnitude = np.abs(samples.astype(np.int32))
    effective = min(buckets, count)
    edges = np.linspace(0, count, effective + 1).astype(np.int64)
    starts = edges[:-1]
    peaks = np.maximum.reduceat(magnitude, starts) / 32768.0
    return Waveform(
        buckets=effective,
        duration=round(duration, 3),
        sample_rate=sample_rate,
        peaks=[round(float(value), 3) for value in peaks],
    )
