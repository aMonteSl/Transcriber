"""Punto de entrada de la API de Class Transcriber.

Arranque en desarrollo:

    uvicorn app.main:app --reload
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.error_handlers import register_exception_handlers
from app.api.router import build_api_router
from app.api.routes.documents import REPORT_HEADER
from app.core.config import Settings, get_settings
from app.core.container import ServiceContainer, build_container
from app.core.exceptions import FFmpegNotAvailableError
from app.core.logging import configure_logging, get_logger
from app.core.version import __version__
from app.services.transcription.device import resolve_device

logger = get_logger(__name__)

_DESCRIPTION = (
    "API de transcripcion de clases universitarias largas (60-120 min) con "
    "contenido mixto espanol/ingles y terminologia tecnica."
)


def _log_startup_diagnostics(container: ServiceContainer) -> None:
    """Registra el estado de las dependencias externas al arrancar."""
    settings = container.settings

    ffmpeg_version = container.audio_service.ffmpeg_version
    if ffmpeg_version:
        logger.info("FFmpeg detectado: %s", ffmpeg_version)
    else:
        message = "FFmpeg NO esta disponible: no se podra procesar audio."
        if settings.check_ffmpeg_on_startup:
            logger.warning("%s Instalalo y comprueba 'ffmpeg -version'.", message)
        else:
            logger.debug(message)

    selection = resolve_device(settings, container.hardware)
    logger.info(
        "Transcripcion: modelo=%s dispositivo=%s precision=%s (solicitado: %s)",
        settings.whisper_model,
        selection.device,
        selection.compute_type,
        selection.requested_device,
    )
    if selection.gpu.available:
        logger.info("GPU: %s", selection.gpu.display_name)
    if selection.fallback_reason:
        logger.warning(selection.fallback_reason)

    engine = container.transcription_service
    issue = engine.runtime_issue()
    if issue:
        logger.warning("Motor de transcripcion NO operativo: %s", issue)


def _run_startup_cleanup(container: ServiceContainer) -> None:
    """Borra los restos de ejecuciones anteriores.

    El registro de trabajos vive en memoria: al arrancar no hay ninguno en
    curso, asi que todo temporal o grabacion sin transcripcion pertenece a un
    trabajo que murio con el proceso anterior. No se reanuda nada.
    """
    if not container.settings.cleanup_on_startup:
        logger.debug("Limpieza de arranque desactivada por configuracion.")
        return

    report = container.cleanup_service.cleanup_orphans()
    if report.total:
        logger.info("Restos de ejecuciones anteriores eliminados: %s", report.describe())


def _purge_expired_trash(container: ServiceContainer) -> None:
    """Elimina las entradas de la papelera que superan la retencion configurada.

    Un problema en la papelera nunca impide arrancar: se registra y se sigue.
    """
    try:
        purged = container.trash_service.purge_expired()
    except Exception:
        logger.exception("No se pudo purgar la papelera; se continua sin purgar.")
        return
    if purged:
        logger.info(
            "Papelera: %d entrada(s) caducada(s) eliminada(s) (retencion: %d dias)",
            purged,
            container.settings.trash_retention_days,
        )


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Prepara directorios, limpia restos y comprueba dependencias al arrancar."""
    container: ServiceContainer = app.state.container
    container.settings.ensure_directories()
    _run_startup_cleanup(container)
    _purge_expired_trash(container)
    _log_startup_diagnostics(container)
    logger.info(
        "%s v%s listo en %s",
        container.settings.app_name,
        __version__,
        container.settings.app_env.value,
    )
    yield
    # Al apagar, los trabajos en curso mueren con el proceso: sus archivos los
    # barrera la limpieza del siguiente arranque.
    logger.info("Apagando %s", container.settings.app_name)


def create_app(settings: Settings | None = None) -> FastAPI:
    """Crea la aplicacion FastAPI (factoria, para poder testearla aislada)."""
    settings = settings or get_settings()
    configure_logging(settings)

    app = FastAPI(
        title="Class Transcriber",
        description=_DESCRIPTION,
        version=__version__,
        lifespan=lifespan,
        docs_url="/docs",
        openapi_url="/openapi.json",
    )
    app.state.container = build_container(settings)

    # CORS restringido a los origenes declarados en configuracion.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["*"],
        # El navegador solo deja leer estas cabeceras de una respuesta de otro
        # origen si se declaran: el nombre del archivo descargado y el informe
        # del limpiador viajan en ellas.
        expose_headers=["Content-Disposition", REPORT_HEADER],
    )

    register_exception_handlers(app)
    app.include_router(build_api_router(settings.api_v1_prefix))

    @app.get("/", tags=["meta"], summary="Informacion basica del servicio")
    def root() -> dict[str, str]:
        return {
            "service": settings.app_name,
            "version": __version__,
            "docs": "/docs",
            "api": settings.api_v1_prefix,
        }

    return app


app = create_app()


def check_ffmpeg_or_raise() -> None:
    """Comprobacion explicita de FFmpeg, util desde scripts auxiliares."""
    container = build_container()
    if not container.audio_service.ffmpeg_available:
        raise FFmpegNotAvailableError("FFmpeg no esta disponible en el PATH.")
