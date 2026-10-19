"""Tests de los endpoints del limpiador de marcas invisibles."""

from __future__ import annotations

import io
import json
import zipfile
from urllib.parse import unquote

from fastapi.testclient import TestClient

from tests.services.test_sanitize_documents import DIRTY_TEXT, build_docx, build_pdf

ANALYZE = "/api/v1/documents/analyze"
CLEAN = "/api/v1/documents/clean"


def read_report(response: object) -> dict:
    """Informe que viaja en la cabecera de la descarga."""
    return json.loads(unquote(response.headers["x-sanitize-report"]))  # type: ignore[attr-defined]


# -- Capacidades -------------------------------------------------------------


def test_capabilities_describe_formatos_y_limites(client: TestClient) -> None:
    response = client.get("/api/v1/documents/capabilities")
    body = response.json()

    assert response.status_code == 200
    assert {".txt", ".md", ".docx", ".odt", ".pdf"} <= set(body["extensions"])
    assert body["max_size_mb"] >= 1
    assert body["ruleset"] == "v1"
    assert "docx" in body["rewrites_text"]


# -- Analisis ----------------------------------------------------------------


def test_analyze_informa_sin_devolver_el_documento(client: TestClient) -> None:
    response = client.post(ANALYZE, files={"file": ("notas.txt", DIRTY_TEXT.encode())})
    body = response.json()

    assert response.status_code == 200
    assert body["filename"] == "notas-limpio.txt"
    assert body["cleaned_size_bytes"] is None
    assert body["total"] > 0
    assert body["removed"] > 0
    assert body["clean"] is False
    assert {"zero_width", "exotic_space"} <= {f["kind"] for f in body["findings"]}


def test_analyze_marca_la_raya_como_detectada_pero_no_eliminada(client: TestClient) -> None:
    response = client.post(ANALYZE, files={"file": ("dialogo.txt", "\u2014 Hola".encode())})
    finding = response.json()["findings"][0]

    assert finding["kind"] == "typography"
    assert finding["removed"] is False


def test_analyze_con_la_opcion_activada_marca_la_raya_como_eliminable(
    client: TestClient,
) -> None:
    response = client.post(
        ANALYZE,
        files={"file": ("dialogo.txt", "\u2014 Hola".encode())},
        data={"normalize_punctuation": "true"},
    )
    assert response.json()["findings"][0]["removed"] is True


def test_analyze_declara_limpio_un_documento_sin_marcas(client: TestClient) -> None:
    response = client.post(ANALYZE, files={"file": ("limpio.txt", b"Texto normal.")})
    body = response.json()

    assert body["clean"] is True
    assert body["findings"] == []


# -- Limpieza ----------------------------------------------------------------


def test_clean_devuelve_el_documento_limpio_como_descarga(client: TestClient) -> None:
    response = client.post(CLEAN, files={"file": ("notas.txt", DIRTY_TEXT.encode())})
    text = response.content.decode("utf-8")

    assert response.status_code == 200
    assert "\u200b" not in text and "\u00a0" not in text
    # El espanol correcto sale intacto, con su raya y sus signos de apertura.
    assert "\u00bfSobrevive el espa\u00f1ol? \u00a1S\u00ed! \u2014" in text
    assert "notas-limpio.txt" in response.headers["content-disposition"]
    assert response.headers["cache-control"] == "no-store"


def test_clean_lleva_el_informe_en_la_cabecera(client: TestClient) -> None:
    response = client.post(CLEAN, files={"file": ("notas.txt", DIRTY_TEXT.encode())})
    report = read_report(response)

    assert report["filename"] == "notas-limpio.txt"
    assert report["cleaned_size_bytes"] == len(response.content)
    assert report["removed"] > 0


def test_clean_conserva_las_tildes_del_nombre_original(client: TestClient) -> None:
    response = client.post(CLEAN, files={"file": ("informe a\u00f1o.txt", b"hola")})
    disposition = response.headers["content-disposition"]

    # Dos formas: la ASCII para los clientes antiguos y la UTF-8 (RFC 5987).
    assert 'filename="informe_ano-limpio.txt"' in disposition
    assert "filename*=UTF-8''informe%20a%C3%B1o-limpio.txt" in disposition


def test_clean_de_un_docx_devuelve_un_docx_que_sigue_abriendose(client: TestClient) -> None:
    response = client.post(CLEAN, files={"file": ("informe.docx", build_docx())})

    assert response.status_code == 200
    assert response.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument"
    )
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        assert archive.testzip() is None
        assert archive.namelist()[0] == "[Content_Types].xml"
        assert "marca oculta" not in archive.read("word/document.xml").decode()


def test_clean_de_un_pdf_limpia_el_texto_y_los_metadatos(client: TestClient) -> None:
    response = client.post(
        CLEAN, files={"file": ("informe.pdf", build_pdf(visible="prue\u00adba"))}
    )
    report = read_report(response)
    kinds = {finding["kind"]: finding for finding in report["findings"]}

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    assert kinds["soft_hyphen"]["removed"] is True
    assert kinds["metadata"]["removed"] is True
    assert kinds["hidden_text"]["removed"] is True


def test_clean_no_cambia_nada_si_se_apagan_todas_las_opciones(client: TestClient) -> None:
    payload = {"file": ("notas.txt", DIRTY_TEXT.encode())}
    response = client.post(
        CLEAN,
        files=payload,
        data={
            "remove_invisible": "false",
            "normalize_spaces": "false",
            "strip_metadata": "false",
            "remove_hidden_content": "false",
        },
    )
    report = read_report(response)

    assert response.content.decode("utf-8") == DIRTY_TEXT
    assert report["total"] > 0  # pero sigue informando de lo que hay
    assert report["removed"] == 0


# -- Errores -----------------------------------------------------------------


def test_un_formato_no_soportado_devuelve_415(client: TestClient) -> None:
    response = client.post(CLEAN, files={"file": ("programa.exe", b"MZ\x90\x00")})

    assert response.status_code == 415
    assert response.json()["error"] == "UNSUPPORTED_DOCUMENT"


def test_un_contenido_que_no_coincide_con_la_extension_devuelve_415(
    client: TestClient,
) -> None:
    response = client.post(CLEAN, files={"file": ("falso.pdf", b"no soy un pdf")})

    assert response.status_code == 415
    assert response.json()["error"] == "UNSUPPORTED_DOCUMENT"


def test_un_documento_demasiado_grande_devuelve_413(client: TestClient) -> None:
    container = client.app.state.container  # type: ignore[attr-defined]
    limit = container.settings.sanitize_max_size_mb * 1024 * 1024
    response = client.post(CLEAN, files={"file": ("grande.txt", b"x" * (limit + 1))})

    assert response.status_code == 413
    assert response.json()["error"] == "DOCUMENT_TOO_LARGE"


def test_un_docx_corrupto_devuelve_422(client: TestClient) -> None:
    response = client.post(CLEAN, files={"file": ("roto.docx", build_docx()[:200])})

    assert response.status_code == 422
    assert response.json()["error"] == "DOCUMENT_CORRUPT"


# -- El limpiador no toca el resto de la aplicacion --------------------------


def test_el_limpiador_no_crea_clases_ni_trabajos(client: TestClient) -> None:
    """Es un apartado aparte: no aparece nada en la biblioteca ni en trabajos."""
    client.post(CLEAN, files={"file": ("notas.txt", DIRTY_TEXT.encode())})

    assert client.get("/api/v1/jobs").json()["jobs"] == []
    assert client.get("/api/v1/transcriptions").json()["transcriptions"] == []


def test_el_limpiador_no_escribe_en_los_directorios_de_datos(client: TestClient) -> None:
    container = client.app.state.container  # type: ignore[attr-defined]
    data_dir = container.settings.data_dir
    before = sorted(path.name for path in data_dir.rglob("*") if path.is_file())

    client.post(CLEAN, files={"file": ("informe.docx", build_docx())})

    after = sorted(path.name for path in data_dir.rglob("*") if path.is_file())
    assert before == after
