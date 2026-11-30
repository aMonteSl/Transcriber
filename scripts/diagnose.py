"""Diagnostico del entorno de Class Transcriber.

Comprueba lo que la aplicacion necesita para arrancar y transcribir, y dice
cual es el problema exacto cuando algo falla. Se ejecuta con el Python del
entorno virtual del backend y **solo usa la biblioteca estandar**: tiene que
funcionar precisamente cuando las dependencias faltan o estan rotas.

    python scripts/diagnose.py              informe legible
    python scripts/diagnose.py --json       para consumirlo desde otro script
    python scripts/diagnose.py --quick      sin cargar PyTorch ni pyannote

`--quick` es lo que usa el lanzador en cada arranque: los paquetes opcionales
(PyTorch, pyannote) solo se buscan en disco. Importarlos de verdad cuesta de
10 s a mas de un minuto con el disco frio, y durante ese rato el arranque
parecia colgado sin motivo.

Codigo de salida: 0 si todo lo imprescindible esta, 1 si falta algo.
"""

from __future__ import annotations

import argparse
import importlib
import importlib.metadata
import importlib.util
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

#: Modulos imprescindibles: sin ellos la API no arranca.
REQUIRED = {
    "fastapi": "fastapi",
    "uvicorn": "uvicorn",
    "pydantic": "pydantic",
    "pydantic_settings": "pydantic-settings",
    "dotenv": "python-dotenv",
    "multipart": "python-multipart",
    "yaml": "PyYAML",
    "numpy": "numpy",
    "av": "av",
    "ctranslate2": "ctranslate2",
    "faster_whisper": "faster-whisper",
}

#: Modulos opcionales: la aplicacion funciona sin ellos (con menos cosas).
#: modulo -> (distribucion de pip, etiqueta).
OPTIONAL = {
    "torch": ("torch", "torch (diarizacion de hablantes)"),
    "pyannote.audio": ("pyannote.audio", "pyannote.audio (diarizacion de hablantes)"),
    "pytest": ("pytest", "pytest (solo para los tests)"),
    "ruff": ("ruff", "ruff (solo para el linter)"),
}

#: Limite de cada comando externo. Son consultas de version: si tardan mas que
#: esto, algo va mal y es mejor seguir sin el dato que dejar el arranque parado.
COMMAND_TIMEOUT_SECONDS = 10
#: `nvidia-smi` se queda esperando al driver cuando la GPU esta suspendida.
GPU_QUERY_TIMEOUT_SECONDS = 5

#: Librerias CUDA que CTranslate2 carga en tiempo de ejecucion (Windows).
CUDA_LIBRARIES = {
    "win32": ("cublas64_12.dll", "cudnn64_9.dll"),
    "linux": ("libcublas.so.12", "libcudnn.so.9"),
}

#: El Control de aplicaciones de Windows (Smart App Control / WDAC) bloquea las
#: DLL sin firma reconocida. El mensaje cambia con el idioma del sistema.
_APP_CONTROL = re.compile(
    r"control de aplicaciones|application control|code integrity|integridad de c|"
    r"directiva de seguridad|security policy blocked",
    re.IGNORECASE,
)


@dataclass
class Check:
    """Una comprobacion: que es, si esta y por que no."""

    name: str
    ok: bool
    detail: str = ""
    #: Lo bloquea el Control de aplicaciones de Windows, no falta de verdad.
    blocked: bool = False
    #: Sin el, la aplicacion no arranca.
    required: bool = True

    @property
    def status(self) -> str:
        if self.ok:
            return "ok"
        if self.blocked:
            return "bloqueado"
        return "falta" if self.required else "opcional"


@dataclass
class Report:
    python: str = ""
    platform: str = ""
    packages: list[Check] = field(default_factory=list)
    tools: list[Check] = field(default_factory=list)
    gpu: list[Check] = field(default_factory=list)

    @property
    def all_checks(self) -> list[Check]:
        return [*self.packages, *self.tools, *self.gpu]

    @property
    def missing_packages(self) -> list[str]:
        """Paquetes que hay que instalar (los bloqueados no se arreglan con pip)."""
        return [
            c.name for c in self.packages if not c.ok and not c.blocked and c.required
        ]

    @property
    def blocked(self) -> list[Check]:
        return [c for c in self.all_checks if c.blocked]

    @property
    def ready(self) -> bool:
        return all(c.ok for c in self.all_checks if c.required)


def _import(module: str) -> tuple[bool, str, bool]:
    """Importa de verdad (no solo `find_spec`): asi se ven las DLL bloqueadas."""
    try:
        loaded = importlib.import_module(module)
    except ImportError as exc:
        message = str(exc)
        if _APP_CONTROL.search(message):
            return False, message, True
        return False, message, False
    except Exception as exc:  # pragma: no cover - defensivo
        return False, f"{type(exc).__name__}: {exc}", False
    version = getattr(loaded, "__version__", "")
    return True, str(version), False


def _installed(module: str, distribution: str) -> tuple[bool, str, bool]:
    """Mira si el paquete esta en disco, SIN importarlo.

    No detecta una DLL bloqueada por Windows (eso solo se ve importando), pero
    es instantaneo. Solo se usa con los paquetes opcionales en modo `--quick`.
    """
    try:
        found = importlib.util.find_spec(module) is not None
    except (ImportError, ValueError):
        found = False
    if not found:
        return False, "no instalado", False
    try:
        version = importlib.metadata.version(distribution)
    except importlib.metadata.PackageNotFoundError:
        version = ""
    return True, version, False


def check_packages(report: Report, *, quick: bool = False) -> None:
    for module, package in REQUIRED.items():
        ok, detail, blocked = _import(module)
        report.packages.append(
            Check(name=package, ok=ok, detail=detail, blocked=blocked, required=True)
        )
    for module, (distribution, label) in OPTIONAL.items():
        if quick:
            ok, detail, blocked = _installed(module, distribution)
        else:
            ok, detail, blocked = _import(module)
        report.packages.append(
            Check(name=label, ok=ok, detail=detail, blocked=blocked, required=False)
        )


def _command_version(
    command: str, *args: str, timeout: float = COMMAND_TIMEOUT_SECONDS
) -> str:
    try:
        output = subprocess.run(  # comandos fijos, sin entrada del usuario
            [command, *args],
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return f"no se pudo ejecutar: {exc}"
    return (
        (output.stdout or output.stderr or "").strip().splitlines()[0:1][0]
        if output.stdout or output.stderr
        else ""
    )


def check_tools(report: Report) -> None:
    ffmpeg = shutil.which("ffmpeg")
    report.tools.append(
        Check(
            name="FFmpeg",
            ok=ffmpeg is not None,
            detail=_command_version("ffmpeg", "-version")
            if ffmpeg
            else "no esta en el PATH",
            required=True,
        )
    )
    ffprobe = shutil.which("ffprobe")
    report.tools.append(
        Check(
            name="ffprobe",
            ok=ffprobe is not None,
            detail=ffprobe or "no esta en el PATH (viene con FFmpeg)",
            required=True,
        )
    )
    node = shutil.which("node")
    report.tools.append(
        Check(
            name="Node.js",
            ok=node is not None,
            detail=_command_version("node", "--version")
            if node
            else "no esta en el PATH",
            required=True,
        )
    )
    npm = shutil.which("npm") or shutil.which("npm.cmd")
    report.tools.append(
        Check(
            name="npm",
            ok=npm is not None,
            detail=npm or "no esta en el PATH",
            required=True,
        )
    )


def _cuda_library_dirs() -> list[Path]:
    """Carpetas de las DLL de cuBLAS/cuDNN dentro del entorno virtual."""
    try:
        import nvidia
    except ImportError:
        return []
    dirs: list[Path] = []
    for base in getattr(nvidia, "__path__", []):
        for sub in ("bin", "lib"):
            dirs.extend(path for path in Path(base).glob(f"*/{sub}") if path.is_dir())
    return dirs


def check_gpu(report: Report) -> None:
    """La GPU es opcional (en CPU todo funciona, mas lento), pero se informa."""
    smi = shutil.which("nvidia-smi")
    name = ""
    if smi:
        name = _command_version(
            "nvidia-smi",
            "--query-gpu=name",
            "--format=csv,noheader",
            timeout=GPU_QUERY_TIMEOUT_SECONDS,
        )
    report.gpu.append(
        Check(
            name="GPU NVIDIA",
            ok=bool(smi and name and "no se pudo" not in name),
            detail=name or "no detectada: se transcribira en CPU (mucho mas lento)",
            required=False,
        )
    )

    libraries = CUDA_LIBRARIES.get(sys.platform, ())
    dirs = _cuda_library_dirs()
    found = {
        library: any((directory / library).exists() for directory in dirs)
        for library in libraries
    }
    missing = [library for library, present in found.items() if not present]
    report.gpu.append(
        Check(
            name="Runtime CUDA (cuBLAS + cuDNN)",
            ok=bool(libraries) and not missing,
            detail=(
                f"faltan: {', '.join(missing)}. Instala nvidia-cublas-cu12 y nvidia-cudnn-cu12"
                if missing
                else f"{len(dirs)} carpetas en el entorno virtual"
            ),
            required=False,
        )
    )

    devices = ""
    try:
        for directory in dirs:  # el proceso debe poder cargar las DLL
            if hasattr(os, "add_dll_directory"):
                os.add_dll_directory(str(directory))
        import ctranslate2

        devices = str(ctranslate2.get_cuda_device_count())
    except ImportError as exc:
        devices = ""
        blocked = bool(_APP_CONTROL.search(str(exc)))
        report.gpu.append(
            Check(
                name="CUDA para faster-whisper",
                ok=False,
                detail=str(exc),
                blocked=blocked,
                required=False,
            )
        )
        return
    except Exception as exc:  # pragma: no cover - defensivo
        devices = f"error: {exc}"

    report.gpu.append(
        Check(
            name="CUDA para faster-whisper",
            ok=devices.isdigit() and int(devices) > 0,
            detail=(
                f"dispositivos visibles: {devices}"
                if devices.isdigit()
                else devices or "sin informacion"
            ),
            required=False,
        )
    )


def app_control_enabled() -> bool | None:
    """True si el Control de aplicaciones inteligente esta activo (solo Windows)."""
    if sys.platform != "win32":
        return None
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\CI\Policy"
        ) as key:
            value, _ = winreg.QueryValueEx(key, "VerifiedAndReputablePolicyState")
    except OSError:
        return None
    # 0 = desactivado, 1 = activado (bloquea), 2 = evaluacion.
    return int(value) == 1


def build_report(*, quick: bool = False) -> Report:
    report = Report(python=platform.python_version(), platform=platform.platform())
    check_packages(report, quick=quick)
    check_tools(report)
    check_gpu(report)
    return report


def render(report: Report) -> None:
    print(f"Python {report.python}  ({sys.executable})")
    print()
    for title, checks in (
        ("Paquetes de Python", report.packages),
        ("Herramientas", report.tools),
        ("GPU", report.gpu),
    ):
        print(f"-- {title}")
        for check in checks:
            symbol = {
                "ok": "[OK]",
                "falta": "[FALTA]",
                "bloqueado": "[BLOQUEADO]",
                "opcional": "[-]",
            }[check.status]
            print(
                f"  {symbol:12s} {check.name}"
                + (f"  {check.detail}" if check.detail else "")
            )
        print()

    if report.blocked:
        print(
            "El Control de aplicaciones de Windows esta bloqueando archivos del entorno."
        )
        print("No es que falten: estan instalados, pero Windows no deja cargarlos.")
        print()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="Salida en JSON.")
    parser.add_argument(
        "--quick",
        action="store_true",
        help="No importa los paquetes opcionales pesados (PyTorch, pyannote).",
    )
    args = parser.parse_args()

    report = build_report(quick=args.quick)
    if args.json:
        payload = {
            "python": report.python,
            "executable": sys.executable,
            "platform": report.platform,
            "ready": report.ready,
            "missing_packages": report.missing_packages,
            "app_control_enabled": app_control_enabled(),
            "packages": [{**asdict(c), "status": c.status} for c in report.packages],
            "tools": [{**asdict(c), "status": c.status} for c in report.tools],
            "gpu": [{**asdict(c), "status": c.status} for c in report.gpu],
        }
        print(json.dumps(payload, ensure_ascii=False))
    else:
        render(report)
    return 0 if report.ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
