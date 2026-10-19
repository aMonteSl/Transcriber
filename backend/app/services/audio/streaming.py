"""Descarga en streaming de la salida de un proceso FFmpeg.

`transcode_stream` arranca FFmpeg escribiendo en `pipe:1`; aqui se convierte
esa tuberia en una respuesta HTTP sin cargar el archivo en memoria y con dos
garantias:

- **Nunca un 200 vacio**: antes de responder se espera el primer trozo. Si el
  proceso muere sin producir nada, la peticion falla con un error JSON (422).
- **El proceso nunca queda huerfano**: `FFmpegStreamingResponse` cierra el
  proceso en el `finally` de `__call__`, que se ejecuta tanto si la descarga
  termina como si el cliente desconecta a medias (el `finally` de un generador
  o el parametro `background` no son fiables en todas las versiones de la
  especificacion ASGI).

Windows tiene tuberias de ~4 KB: `stderr` se drena en un hilo daemon para que
un aviso largo de FFmpeg no bloquee la salida.
"""

from __future__ import annotations

import contextlib
import subprocess
import threading
from collections import deque
from collections.abc import Callable, Iterator, Mapping

from starlette.responses import StreamingResponse
from starlette.types import Receive, Scope, Send

from app.core.exceptions import AudioProcessingError
from app.core.logging import get_logger

logger = get_logger(__name__)

_CHUNK_SIZE = 64 * 1024
_FIRST_CHUNK_TIMEOUT = 15.0
_TERMINATE_GRACE = 2.0


class FFmpegStream:
    """Lee la salida de un FFmpeg en marcha, trozo a trozo, y sabe cerrarlo."""

    def __init__(
        self,
        process: subprocess.Popen[bytes],
        *,
        chunk_size: int = _CHUNK_SIZE,
        first_chunk_timeout: float = _FIRST_CHUNK_TIMEOUT,
        on_close: Callable[[], None] | None = None,
    ) -> None:
        self._process = process
        self._chunk_size = chunk_size
        self._first_chunk_timeout = first_chunk_timeout
        self._on_close = on_close
        self._first_chunk: bytes | None = None
        self._closed = False
        self._lock = threading.Lock()
        self._stderr: deque[str] = deque(maxlen=50)
        if process.stderr is not None:
            threading.Thread(target=self._drain_stderr, daemon=True).start()

    # -- Ciclo de vida ------------------------------------------------------

    def start(self) -> bytes:
        """Bloquea hasta el primer trozo. Lanza si FFmpeg no produce nada."""
        assert self._process.stdout is not None
        result: dict[str, bytes | None] = {}

        def _read_first() -> None:
            try:
                result["chunk"] = self._process.stdout.read(self._chunk_size)  # type: ignore[union-attr]
            except (OSError, ValueError):  # pragma: no cover - tuberia cerrada
                result["chunk"] = b""

        reader = threading.Thread(target=_read_first, daemon=True)
        reader.start()
        reader.join(self._first_chunk_timeout)
        if reader.is_alive():
            self.close()
            raise AudioProcessingError(
                "FFmpeg no produjo audio a tiempo.",
                detail=f"Sin datos tras {self._first_chunk_timeout:g} s.",
            )
        chunk = result.get("chunk") or b""
        if not chunk:
            returncode = self._process.wait(timeout=_TERMINATE_GRACE)
            self.close()
            raise AudioProcessingError(
                "FFmpeg no pudo convertir la grabacion.",
                detail=self._stderr[-1] if self._stderr else f"Codigo de salida {returncode}.",
            )
        self._first_chunk = chunk
        return chunk

    def iter_chunks(self) -> Iterator[bytes]:
        """Primer trozo (ya leido) y el resto de la salida hasta el final."""
        if self._first_chunk is None:
            self.start()
        assert self._first_chunk is not None
        yield self._first_chunk
        stdout = self._process.stdout
        assert stdout is not None
        while True:
            try:
                chunk = stdout.read(self._chunk_size)
            except (OSError, ValueError):  # tuberia cerrada por `close()`
                return
            if not chunk:
                return
            yield chunk

    def close(self) -> None:
        """Termina el proceso (si sigue vivo) y libera la tuberia. Idempotente."""
        with self._lock:
            if self._closed:
                return
            self._closed = True
        process = self._process
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=_TERMINATE_GRACE)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=_TERMINATE_GRACE)
        for pipe in (process.stdout, process.stdin):
            if pipe is not None:
                with contextlib.suppress(OSError):
                    pipe.close()
        if self._on_close is not None:
            try:
                self._on_close()
            except Exception:  # pragma: no cover - defensivo
                logger.warning("Fallo al cerrar la descarga", exc_info=True)

    @property
    def closed(self) -> bool:
        return self._closed

    @property
    def stderr_tail(self) -> list[str]:
        return list(self._stderr)

    # -- Internos -----------------------------------------------------------

    def _drain_stderr(self) -> None:
        stderr = self._process.stderr
        assert stderr is not None
        try:
            for raw in iter(stderr.readline, b""):
                line = raw.decode("utf-8", errors="replace").strip()
                if line:
                    self._stderr.append(line)
        except (OSError, ValueError):  # pragma: no cover - tuberia cerrada
            pass


class FFmpegStreamingResponse(StreamingResponse):
    """`StreamingResponse` que cierra el proceso FFmpeg pase lo que pase."""

    def __init__(
        self,
        stream: FFmpegStream,
        *,
        media_type: str,
        filename: str,
        headers: Mapping[str, str] | None = None,
    ) -> None:
        self._stream = stream
        merged = {
            "Content-Disposition": content_disposition(filename),
            "Cache-Control": "no-store",
            **(headers or {}),
        }
        super().__init__(stream.iter_chunks(), media_type=media_type, headers=merged)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            self._stream.close()


def content_disposition(filename: str) -> str:
    """`attachment` con nombre ASCII de respaldo y nombre UTF-8 (RFC 6266)."""
    from urllib.parse import quote

    ascii_name = filename.encode("ascii", "ignore").decode() or "audio"
    ascii_name = ascii_name.replace('"', "").replace("\\", "")
    return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename)}"
