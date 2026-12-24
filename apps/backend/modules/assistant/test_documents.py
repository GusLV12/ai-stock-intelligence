"""Documentos del asistente: lectura, búsqueda y cita. PDF ficticio escrito a mano, sin red ni modelo real."""

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from . import api as assistant_api
from .agent import run_chat, suggest_tool
from .documents import DocumentError, add_document, missing_words, search, tokens
from .models import Document, DocumentPassage
from .test_agent import FakeClient, call, say
from .toolkit import execute_tool

URL = "/api/v1/assistant/documents"


def pdf(*pages) -> bytes:
    """PDF mínimo válido, con una línea de texto por página."""
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        None,
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    kids = []
    for text in pages:
        stream = f"BT /F1 12 Tf 50 700 Td ({text}) Tj ET" if text else ""
        objects.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {len(objects)} 0 R "
            "/Resources << /Font << /F1 3 0 R >> >> >>"
        )
        kids.append(f"{len(objects)} 0 R")
    objects[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>"
    out, offsets = b"%PDF-1.4\n", []
    for i, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{body}\nendobj\n".encode("latin-1")
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    return out + f"trailer << /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode()


@pytest.fixture
def ana(db):
    return get_user_model().objects.create_user("ana", password="x")


@pytest.fixture
def informe(ana):
    pages = (
        "Cover page of the annual report",
        "Total revenue was 1,250 million, up 12.5% from 2025",
        "Risk factors: suppliers",
    )
    return add_document(ana, "ficticio-10k.pdf", pdf(*pages))


def test_encuentra_la_pagina_aunque_pregunte_en_espanol(ana, informe):
    found = search(ana, "¿Cuáles fueron los ingresos según el informe?")
    assert (found[0]["document"], found[0]["page"]) == ("ficticio-10k.pdf", 2) and "1,250" in found[0]["text"]
    assert search(ana, "¿Qué riesgos menciona?")[0]["page"] == 3
    assert search(ana, "elefantes") == [] == search(ana, "¿qué dice el documento?")


def test_palabras_sin_acentos_ni_plurales():
    assert tokens("Los márgenes y las ACCIONES de 2026") == ["margen", "accion", "2026"]


def test_la_respuesta_lleva_la_cita_del_sistema_y_verifica_cifras(ana, informe):
    model = FakeClient(
        call("search_documents", query="revenue"), say("Ingresos de 1,250 millones (+12.5%) y margen de 47%.")
    )
    res = run_chat(ana, "¿Qué ingresos dice el informe?", [], model)
    assert res.unverified_numbers == ["47%"]  # las del fragmento valen; la inventada se marca
    assert res.sources[0]["passages"][0]["page"] == 2


def test_un_cero_inventado_se_marca(ana):
    add_document(ana, "ficticio.txt", b"La empresa ficticia tiene 3 fabricas y 12 clientes.")
    ask = "Según el documento, ¿cuántos empleados tiene la empresa?"
    search_call = call("search_documents", query="empleados empresa")
    res = run_chat(ana, ask, [], FakeClient(search_call, say("La empresa tiene 0 empleados.")))
    assert res.unverified_numbers == ["0"]
    ok = "Según el documento (página 1):\n1. Tiene 3 fábricas.\n2. Tiene 12 clientes."
    assert run_chat(ana, ask, [], FakeClient(search_call, say(ok))).unverified_numbers == []


def test_el_modelo_sabe_que_palabras_no_aparecen(ana, informe):
    found = search(ana, "ingresos y empleados")
    assert missing_words("¿Cuáles fueron los ingresos y los empleados?", found) == [
        "empleado"
    ]  # «revenue» sí está
    note = execute_tool(ana, "search_documents", {"query": "ingresos y empleados"})["data"]["note"]
    assert "no mencionan: empleado." in note
    assert execute_tool(ana, "search_documents", {"query": "ingresos"})["data"]["note"] is None


def test_si_el_modelo_no_busca_lo_hace_el_sistema(ana, informe):
    res = run_chat(
        ana,
        "¿Qué dice el documento sobre riesgos?",
        [],
        FakeClient(say("No sé."), say("Habla de proveedores.")),
    )
    assert res.tool_calls[0] == {"name": "search_documents", "ok": True, "error": None, "routed": True}
    assert res.sources[0]["passages"][0]["page"] == 3
    assert suggest_tool("¿Cuánto vale mi portafolio?") == "portfolio_summary"


def test_nadie_ve_documentos_ajenos(ana, informe):
    beto = get_user_model().objects.create_user("beto", password="x")
    client = APIClient()
    client.force_authenticate(beto)
    assert search(beto, "revenue") == [] and client.get(URL).json() == []
    assert client.delete(f"{URL}/{informe.id}").status_code == 404 and Document.objects.count() == 1


def test_cargar_repetir_y_borrar(ana):
    client = APIClient()
    client.force_authenticate(ana)

    def upload(name, content):
        return client.post(URL, {"file": SimpleUploadedFile(name, content)}, format="multipart")

    first = upload("a.pdf", pdf("Dividend policy", ""))
    assert first.status_code == 201 and (first.json()["pages"], first.json()["pages_without_text"]) == (2, 1)
    again = upload("otro-nombre.pdf", pdf("Dividend policy", ""))
    assert again.status_code == 400 and "ya está cargado" in str(again.json())
    assert upload("nota.txt", "Política de dividendos".encode()).status_code == 201
    assert client.post(URL).status_code == 400
    assert client.delete(f"{URL}/{first.json()['id']}").status_code == 204
    assert [d["name"] for d in client.get(URL).json()] == ["nota.txt"]
    assert DocumentPassage.objects.count() == 1


@pytest.mark.parametrize(("name", "content", "reason"), [
    ("a.exe", b"MZ", "Solo se aceptan"), ("a.pdf", b"hola", "Solo se aceptan"), ("a.pdf", b"%PDF-1.4 roto", "No se pudo leer"),
    ("a.pdf", pdf(""), "escaneo"), ("a.txt", b"\xff\xfe\x00", "UTF-8"), ("a.txt", b"  ", "escaneo"),
])  # fmt: skip
def test_archivos_que_no_sirven(ana, name, content, reason):
    with pytest.raises(DocumentError, match=reason):
        add_document(ana, name, content)
    assert Document.objects.count() == 0


def test_no_se_pierde_texto_al_partirlo(ana):
    words = [f"palabra{i}" for i in range(500)]
    add_document(ana, "largo.txt", " ".join(words).encode())
    joined = " ".join(DocumentPassage.objects.values_list("text", flat=True))
    assert (
        all(w in joined for w in words)
        and max(map(len, DocumentPassage.objects.values_list("text", flat=True))) <= 700
    )


def test_la_api_devuelve_la_cita(ana, informe, monkeypatch):
    model = FakeClient(call("search_documents", query="revenue"), say("Dice 1,250 millones."))
    model.model = "prueba"
    monkeypatch.setattr(assistant_api, "get_client", lambda: model)
    client = APIClient()
    client.force_authenticate(ana)
    body = client.post("/api/v1/assistant/chat", {"message": "ingresos del informe"}, format="json").json()
    assert (
        body["sources"][0]["passages"][0]["document"] == "ficticio-10k.pdf"
        and body["unverified_numbers"] == []
    )
