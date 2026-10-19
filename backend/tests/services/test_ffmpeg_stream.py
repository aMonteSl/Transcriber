"""Tests de la descarga en streaming (proceso FFmpeg falso)."""

from __future__ import annotations

import asyncio
import contextlib
import io
import subprocess
import threading
import time
from typing import Any

import pytest

from app.core.exceptions import AudioProcessingError
from app.services.audio.streaming import (
    FFmpegStream,
    FFmpegStreamingResponse,
    content_disposition,
)


class SlowPipe(io.BytesIO):
    """Tuberia que tarda en entregar el primer byte."""

    def __init__(self, data: bytes, *, delay: float) -> None:
        super().__init__(data)
        self._delay = delay

    def read(self, size: int = -1) -> bytes:
        time.sleep(self._delay)
        return super().read(size)


class FakeProcess:
    def __init__(
        self,
        *,
        stdout: io.BytesIO | None = None,
        stderr: bytes = b"",
        returncode: int = 0,
        alive: bool = False,
    ) -> None:
        self.stdout = stdout if stdout is not None else io.BytesIO(b"")
        self.stderr = io.BytesIO(stderr)
        self.stdin = None
        self.returncode = returncode
        self._alive = alive
        self.terminated = False
        self.killed = False

    def poll(self) -> int | None:
        return None if self._alive else self.returncode

    def wait(self, timeout: float | None = None) -> int:
        if self._alive and not (self.terminated or self.killed):
            raise subprocess.TimeoutExpired(cmd="ffmpeg", timeout=timeout or 0)
        return self.returncode

    def terminate(self) -> None:
        self.terminated = True
        self._alive = False

    def kill(self) -> None:
        self.killed = True
        self._alive = False


def test_first_chunk_is_read_before_streaming() -> None:
    process = FakeProcess(stdout=io.BytesIO(b"a" * 70_000 + b"tail"))
    stream = FFmpegStream(process, chunk_size=65_536)  # type: ignore[arg-type]

    first = stream.start()
    rest = b"".join(stream.iter_chunks())

    assert len(first) == 65_536
    assert rest == b"a" * 70_000 + b"tail"


def test_failure_before_the_first_chunk_raises_with_stderr(tmp_path: Any) -> None:
    process = FakeProcess(
        stdout=io.BytesIO(b""), stderr=b"warning\nInvalid data found\n", returncode=1
    )
    stream = FFmpegStream(process)  # type: ignore[arg-type]
    time.sleep(0.05)  # deja que el hilo drene stderr

    with pytest.raises(AudioProcessingError) as excinfo:
        stream.start()

    assert excinfo.value.detail == "Invalid data found"
    assert stream.closed is True


def test_no_data_in_time_kills_the_process() -> None:
    process = FakeProcess(stdout=SlowPipe(b"data", delay=0.5), alive=True)
    stream = FFmpegStream(process, first_chunk_timeout=0.05)  # type: ignore[arg-type]

    with pytest.raises(AudioProcessingError):
        stream.start()

    assert process.terminated or process.killed
    assert stream.closed is True


def test_close_is_idempotent_and_releases_the_slot() -> None:
    released: list[int] = []
    process = FakeProcess(stdout=io.BytesIO(b"x"), alive=True)
    stream = FFmpegStream(process, on_close=lambda: released.append(1))  # type: ignore[arg-type]

    stream.close()
    stream.close()

    assert released == [1]
    assert process.terminated is True


@pytest.mark.asyncio
async def test_response_closes_the_process_when_the_client_disconnects() -> None:
    process = FakeProcess(stdout=io.BytesIO(b"x" * 200_000), alive=True)
    stream = FFmpegStream(process, chunk_size=1024)  # type: ignore[arg-type]
    stream.start()
    response = FFmpegStreamingResponse(stream, media_type="audio/mpeg", filename="clase.mp3")
    sent: list[dict[str, Any]] = []
    disconnect = threading.Event()

    async def receive() -> dict[str, Any]:
        return {"type": "http.disconnect"}

    async def send(message: dict[str, Any]) -> None:
        sent.append(message)
        if len(sent) == 3:
            disconnect.set()
            raise RuntimeError("cliente desconectado")

    # Segun la version de Starlette la desconexion cancela el envio (sin
    # excepcion) o el `send` llega a fallar: en ambos casos el proceso se cierra.
    with contextlib.suppress(RuntimeError):
        await response({"type": "http"}, receive, send)

    assert stream.closed is True
    assert process.terminated or process.killed
    start = sent[0]
    headers = {k.decode(): v.decode() for k, v in start["headers"]}
    assert headers["content-type"] == "audio/mpeg"
    assert headers["cache-control"] == "no-store"
    assert headers["content-disposition"].startswith('attachment; filename="clase.mp3"')
    assert "content-length" not in headers


@pytest.mark.asyncio
async def test_response_streams_everything_and_closes() -> None:
    process = FakeProcess(stdout=io.BytesIO(b"abc" * 1000))
    stream = FFmpegStream(process, chunk_size=1000)  # type: ignore[arg-type]
    stream.start()
    response = FFmpegStreamingResponse(stream, media_type="audio/wav", filename="clase.wav")
    bodies: list[bytes] = []
    never = asyncio.Event()

    async def receive() -> dict[str, Any]:
        await never.wait()  # el cliente no desconecta: la escucha queda bloqueada
        return {"type": "http.disconnect"}

    async def send(message: dict[str, Any]) -> None:
        if message["type"] == "http.response.body":
            bodies.append(message.get("body", b""))

    await response({"type": "http"}, receive, send)

    assert b"".join(bodies) == b"abc" * 1000
    assert stream.closed is True


def test_content_disposition_keeps_utf8_and_an_ascii_fallback() -> None:
    header = content_disposition('Clase "1" Señales.mp3')

    assert header.startswith('attachment; filename="Clase 1 Seales.mp3"')
    assert "filename*=UTF-8''Clase%20%221%22%20Se%C3%B1ales.mp3" in header
