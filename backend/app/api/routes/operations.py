"""Endpoints de las operaciones de audio: dividir, recortar, unir, mejorar.

Todas devuelven `202` con el trabajo (`kind=audio_edit`); los productos son
clases nuevas (`product_ids`) que aparecen en la biblioteca o en la bandeja al
terminar. Las fuentes no se modifican nunca.
"""

from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, status

from app.api.dependencies.services import (
    AudioEditWorkflowDep,
    SettingsDep,
    TranscriptionServiceDep,
)
from app.core.logging import get_logger
from app.schemas.job import JobResponse
from app.schemas.operations import (
    EnhanceRequest,
    MergeRequest,
    ProductRequest,
    SplitRequest,
    TrimRequest,
)
from app.services.jobs.audio_edit_workflow import AudioEditWorkflow, ProductSpec
from app.services.transcription.catalog import ensure_known_model

logger = get_logger(__name__)

router = APIRouter(prefix="/operations", tags=["operations"])


def _spec(product: ProductRequest | None) -> ProductSpec | None:
    if product is None:
        return None
    return ProductSpec(title=product.title, subject=product.subject)


def _launch(background_tasks: BackgroundTasks, workflow: AudioEditWorkflow, job_id: str) -> None:
    background_tasks.add_task(workflow.run, job_id)


@router.post(
    "/split",
    response_model=JobResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Dividir una grabacion en varias",
)
def split(
    payload: SplitRequest,
    background_tasks: BackgroundTasks,
    workflow: AudioEditWorkflowDep,
    settings: SettingsDep,
    transcriber: TranscriptionServiceDep,
) -> JobResponse:
    """N cortes -> N+1 clases nuevas (con la transcripcion repartida si se pide).

    Los tiempos aceptan segundos o `hh:mm:ss[.fff]`. `422` si un corte queda
    fuera del audio o demasiado cerca de otro; `409` si la fuente esta en uso
    o la cola de operaciones esta llena.
    """
    model = ensure_known_model(payload.model, settings, transcriber)
    job = workflow.create_split_job(
        payload.source,
        payload.cuts,
        products=[_spec(p) for p in payload.products] if payload.products else None,  # type: ignore[misc]
        inbox=payload.inbox,
        reuse_transcription=payload.reuse_transcription,
        transcribe_after=payload.transcribe_after,
        exact=payload.exact,
        model=model,
    )
    _launch(background_tasks, workflow, job.id)
    logger.info("Job %s: dividir %s en %d partes", job.id, payload.source, len(job.product_ids))
    return JobResponse.from_domain(job)


@router.post(
    "/trim",
    response_model=JobResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Quitar tramos de una grabacion",
)
def trim(
    payload: TrimRequest,
    background_tasks: BackgroundTasks,
    workflow: AudioEditWorkflowDep,
    settings: SettingsDep,
    transcriber: TranscriptionServiceDep,
) -> JobResponse:
    """Elimina los tramos indicados y guarda el resto como una clase nueva."""
    model = ensure_known_model(payload.model, settings, transcriber)
    job = workflow.create_trim_job(
        payload.source,
        payload.remove,
        product=_spec(payload.product),
        inbox=payload.inbox,
        reuse_transcription=payload.reuse_transcription,
        transcribe_after=payload.transcribe_after,
        exact=payload.exact,
        model=model,
    )
    _launch(background_tasks, workflow, job.id)
    logger.info("Job %s: recortar %s (%d tramos)", job.id, payload.source, len(payload.remove))
    return JobResponse.from_domain(job)


@router.post(
    "/merge",
    response_model=JobResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Unir varias grabaciones en una",
)
def merge(
    payload: MergeRequest,
    background_tasks: BackgroundTasks,
    workflow: AudioEditWorkflowDep,
    settings: SettingsDep,
    transcriber: TranscriptionServiceDep,
) -> JobResponse:
    """En el orden dado. Sin recodificar si son compatibles; si no, a AAC."""
    model = ensure_known_model(payload.model, settings, transcriber)
    job = workflow.create_merge_job(
        payload.sources,
        product=_spec(payload.product),
        inbox=payload.inbox,
        reuse_transcription=payload.reuse_transcription,
        transcribe_after=payload.transcribe_after,
        model=model,
    )
    _launch(background_tasks, workflow, job.id)
    logger.info("Job %s: unir %s", job.id, payload.sources)
    return JobResponse.from_domain(job)


@router.post(
    "/enhance",
    response_model=JobResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Mejorar el sonido de una grabacion",
)
def enhance(
    payload: EnhanceRequest,
    background_tasks: BackgroundTasks,
    workflow: AudioEditWorkflowDep,
    settings: SettingsDep,
    transcriber: TranscriptionServiceDep,
) -> JobResponse:
    """Paso alto, reduccion de ruido, normalizacion y/o supresion de silencios (AAC)."""
    model = ensure_known_model(payload.model, settings, transcriber)
    job = workflow.create_enhance_job(
        payload.source,
        product=_spec(payload.product),
        inbox=payload.inbox,
        normalize=payload.normalize,
        denoise=payload.denoise,
        highpass=payload.highpass,
        remove_silence=payload.remove_silence,
        reuse_transcription=payload.reuse_transcription,
        transcribe_after=payload.transcribe_after,
        model=model,
    )
    _launch(background_tasks, workflow, job.id)
    logger.info("Job %s: mejorar %s", job.id, payload.source)
    return JobResponse.from_domain(job)
