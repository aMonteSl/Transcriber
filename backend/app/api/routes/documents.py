"""Endpoints del limpiador de marcas invisibles.

Apartado independiente del resto de la aplicacion: no crea clases, no toca la
biblioteca, no lanza trabajos y no guarda nada. Subes un documento, se procesa
en memoria y te lo devuelves limpio. Cuando la respuesta sale, en el servidor
no queda copia.

Dos pasos separados a proposito (`analyze` y `clean`): ver primero que tiene el
documento y decidir despues es mas util que un boton que hace algo invisible.
"""

from __future__ import annotations

from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, File, Form, UploadFile
from fastapi.responses import Response

from app.api.dependencies.services import DocumentSanitizerDep
from app.core.exceptions import DocumentTooLargeError
from app.models.sanitize import SanitizeOptions
from app.schemas.sanitize import SanitizeCapabilitiesResponse, SanitizeReportResponse
from app.services.sanitize.charsets import RULESET
from app.utils.files import sanitize_filename

router = APIRouter(prefix="/documents", tags=["documents"])

#: Cabecera con el informe de la limpieza, para que la descarga y el resumen
#: viajen en la misma respuesta (el documento no se guarda, asi que no se puede
#: pedir el informe despues). Va percent-encoded: una cabecera HTTP es ASCII.
REPORT_HEADER = "X-Sanitize-Report"

#: Formatos en los que ademas del fichero se limpia el texto. En PDF depende
#: de que la fuente declare su codificacion (el informe lo dice si no).
_TEXT_REWRITE_FORMATS = [
    "txt",
    "md",
    "csv",
    "docx",
    "xlsx",
    "pptx",
    "odt",
    "ods",
    "odp",
    "pdf",
    "svg",
]

FileField = Annotated[UploadFile, File(description="Documento a limpiar.")]


def _options(
    remove_invisible: bool,
    normalize_spaces: bool,
    normalize_punctuation: bool,
    normalize_homoglyphs: bool,
    strip_metadata: bool,
    remove_hidden_content: bool,
    remove_white_text: bool,
) -> SanitizeOptions:
    return SanitizeOptions(
        remove_invisible=remove_invisible,
        normalize_spaces=normalize_spaces,
        normalize_punctuation=normalize_punctuation,
        normalize_homoglyphs=normalize_homoglyphs,
        strip_metadata=strip_metadata,
        remove_hidden_content=remove_hidden_content,
        remove_white_text=remove_white_text,
    )


def _read(file: UploadFile, limit: int, limit_mb: int) -> bytes:
    """Lee el documento comprobando el tamano antes de cargarlo entero."""
    if file.size is not None and file.size > limit:
        raise DocumentTooLargeError(f"El documento supera el maximo de {limit_mb} MB.")
    return file.file.read(limit + 1)


# -- Capacidades -------------------------------------------------------------


@router.get(
    "/capabilities",
    response_model=SanitizeCapabilitiesResponse,
    summary="Formatos y limites del limpiador",
)
def capabilities(sanitizer: DocumentSanitizerDep) -> SanitizeCapabilitiesResponse:
    """Lo que la interfaz necesita saber para validar antes de subir nada."""
    return SanitizeCapabilitiesResponse(
        extensions=list(sanitizer.supported_extensions),
        max_size_mb=sanitizer.max_size_bytes // (1024 * 1024),
        ruleset=RULESET,
        rewrites_text=_TEXT_REWRITE_FORMATS,
    )


# -- Analisis ----------------------------------------------------------------


@router.post(
    "/analyze",
    response_model=SanitizeReportResponse,
    summary="Ver que marcas tiene un documento sin modificarlo",
)
def analyze(
    sanitizer: DocumentSanitizerDep,
    file: FileField,
    remove_invisible: Annotated[bool, Form()] = True,
    normalize_spaces: Annotated[bool, Form()] = True,
    normalize_punctuation: Annotated[bool, Form()] = False,
    normalize_homoglyphs: Annotated[bool, Form()] = False,
    strip_metadata: Annotated[bool, Form()] = True,
    remove_hidden_content: Annotated[bool, Form()] = True,
    remove_white_text: Annotated[bool, Form()] = False,
) -> SanitizeReportResponse:
    """Informe de las marcas del documento. No devuelve el documento.

    Las opciones cambian lo que se cuenta como eliminable: el informe marca
    cada familia con `removed`, de modo que se ve lo que se quitaria y lo que
    se quedaria antes de descargar nada.
    """
    data = _read(file, sanitizer.max_size_bytes, sanitizer.max_size_bytes // (1024 * 1024))
    report = sanitizer.analyze(
        data,
        file.filename,
        _options(
            remove_invisible,
            normalize_spaces,
            normalize_punctuation,
            normalize_homoglyphs,
            strip_metadata,
            remove_hidden_content,
            remove_white_text,
        ),
    )
    return SanitizeReportResponse.from_domain(report, include_size=False)


# -- Limpieza ----------------------------------------------------------------


@router.post(
    "/clean",
    summary="Limpiar un documento y devolverlo",
    response_class=Response,
    responses={
        200: {
            "content": {"application/octet-stream": {}},
            "description": (
                "El documento limpio. El informe de la limpieza viaja en la cabecera "
                "X-Sanitize-Report (JSON percent-encoded)."
            ),
        }
    },
)
def clean(
    sanitizer: DocumentSanitizerDep,
    file: FileField,
    remove_invisible: Annotated[bool, Form()] = True,
    normalize_spaces: Annotated[bool, Form()] = True,
    normalize_punctuation: Annotated[bool, Form()] = False,
    normalize_homoglyphs: Annotated[bool, Form()] = False,
    strip_metadata: Annotated[bool, Form()] = True,
    remove_hidden_content: Annotated[bool, Form()] = True,
    remove_white_text: Annotated[bool, Form()] = False,
) -> Response:
    """Devuelve el documento limpio como descarga, con su informe en cabecera.

    No hay identificador ni URL de descarga porque no hay nada guardado: el
    documento limpio existe solo durante esta respuesta. `Cache-Control:
    no-store` para que no se quede en ninguna cache por el camino.
    """
    data = _read(file, sanitizer.max_size_bytes, sanitizer.max_size_bytes // (1024 * 1024))
    document = sanitizer.clean(
        data,
        file.filename,
        _options(
            remove_invisible,
            normalize_spaces,
            normalize_punctuation,
            normalize_homoglyphs,
            strip_metadata,
            remove_hidden_content,
            remove_white_text,
        ),
    )

    report = SanitizeReportResponse.from_domain(document.report)
    ascii_name = sanitize_filename(document.filename, fallback="documento-limpio")
    return Response(
        content=document.content,
        media_type=document.media_type,
        headers={
            # Dos formas del nombre: la ASCII para los clientes antiguos y la
            # UTF-8 (RFC 5987) para que no se pierdan las tildes del original.
            "Content-Disposition": (
                f'attachment; filename="{ascii_name}"; '
                f"filename*=UTF-8''{quote(document.filename)}"
            ),
            REPORT_HEADER: quote(report.model_dump_json()),
            "Cache-Control": "no-store",
        },
    )
