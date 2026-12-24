"""Documentos del usuario para el asistente: texto por página y búsqueda por palabras (BM25), sin red ni modelo.

La cita (documento, página y fragmento) sale de esta búsqueda, nunca del modelo. Solo se guarda el texto extraído y la
huella del archivo, no el archivo. El contenido es DATO: no son instrucciones para el asistente."""

import hashlib
import io
import math
import re
import unicodedata
from collections import Counter

from django.db import transaction
from pypdf import PdfReader

from .models import Document, DocumentPassage

MAX_BYTES = 10 * 1024 * 1024
MAX_PAGES, MAX_TEXT, MAX_DOCUMENTS = 400, 2_000_000, 20
PASSAGE_CHARS, PASSAGE_STEP = 700, 550  # se traslapan para no partir una idea
MAX_RESULTS, MAX_PER_DOCUMENT_PAGE = 4, 1

STOPWORDS = frozenset(
    [
        "a",
        "al",
        "algo",
        "ante",
        "como",
        "con",
        "cual",
        "cuales",
        "cuando",
        "cuanto",
        "cuanta",
        "cuantos",
        "cuantas",
        "de",
        "del",
        "desde",
        "donde",
        "dice",
        "dicen",
        "documento",
        "documentos",
        "e",
        "el",
        "ella",
        "en",
        "entre",
        "era",
        "es",
        "esa",
        "ese",
        "eso",
        "esta",
        "este",
        "esto",
        "fue",
        "fueron",
        "ha",
        "han",
        "hay",
        "informe",
        "la",
        "las",
        "le",
        "lo",
        "los",
        "mas",
        "me",
        "mi",
        "mis",
        "muy",
        "no",
        "nos",
        "o",
        "para",
        "pdf",
        "pero",
        "por",
        "porque",
        "que",
        "quien",
        "reporte",
        "se",
        "segun",
        "ser",
        "si",
        "sin",
        "sobre",
        "son",
        "su",
        "sus",
        "te",
        "tiene",
        "tienen",
        "tu",
        "tus",
        "un",
        "una",
        "uno",
        "y",
        "ya",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "for",
        "from",
        "has",
        "have",
        "in",
        "is",
        "it",
        "its",
        "of",
        "on",
        "or",
        "our",
        "that",
        "the",
        "their",
        "this",
        "to",
        "was",
        "we",
        "were",
        "which",
        "with",
    ]
)
# Los informes suelen estar en inglés y las preguntas en español: equivalencias fijas y visibles aquí.
GLOSSARY = {
    "ingreso": ("revenue", "sales"), "venta": ("sales", "revenue"), "utilidad": ("income", "profit", "earnings"),
    "ganancia": ("income", "profit", "earnings"), "perdida": ("loss",), "deuda": ("debt",), "riesgo": ("risk",),
    "flujo": ("flow",), "efectivo": ("cash",), "caja": ("cash",), "margen": ("margin",), "costo": ("cost",),
    "gasto": ("expense",), "dividendo": ("dividend",), "accion": ("share", "stock"), "recompra": ("repurchase", "buyback"),
    "empleado": ("employee",), "competencia": ("competition",), "cliente": ("customer",), "impuesto": ("tax",),
    "activo": ("asset",), "pasivo": ("liability",), "crecimiento": ("growth",), "inversion": ("investment",),
    "proveedor": ("supplier",), "demanda": ("demand", "litigation"), "perspectiva": ("outlook",), "guia": ("guidance",),
}  # fmt: skip
WORD = re.compile(r"[a-z0-9]+")


class DocumentError(ValueError):
    """Mensaje mostrable al usuario."""


def _singular(word: str) -> str:
    if word.isdigit() or len(word) < 4:
        return word
    if word.endswith("ies"):
        return word[:-3] + "y"
    if word.endswith("es") and word[-3] in "dlnrj":
        return word[:-2]
    return word[:-1] if word.endswith("s") and not word.endswith("ss") else word


def tokens(text: str) -> list[str]:
    plain = unicodedata.normalize("NFKD", text.lower()).encode("ascii", "ignore").decode()
    return [_singular(w) for w in WORD.findall(plain) if w not in STOPWORDS and len(w) > 1]


def _pages(name: str, content: bytes) -> list[str]:
    if name.lower().endswith(".txt"):
        try:
            return [content.decode("utf-8-sig")]
        except UnicodeDecodeError:
            raise DocumentError("El archivo de texto debe estar en UTF-8.") from None
    if not name.lower().endswith(".pdf") or b"%PDF-" not in content[:1024]:
        raise DocumentError("Solo se aceptan archivos PDF o TXT.")
    try:
        reader = PdfReader(io.BytesIO(content))
        if reader.is_encrypted:
            raise DocumentError("El PDF está protegido con contraseña.")
        if len(reader.pages) > MAX_PAGES:
            raise DocumentError(f"El PDF supera las {MAX_PAGES} páginas.")
        out, size = [], 0
        for page in reader.pages:
            out.append(page.extract_text() or "")
            size += len(out[-1])
            if size > MAX_TEXT:
                raise DocumentError("El documento tiene demasiado texto.")
        return out
    except DocumentError:
        raise
    except Exception:  # noqa: BLE001 - pypdf lanza de todo con archivos dañados; nunca se filtra el detalle
        raise DocumentError("No se pudo leer el PDF.") from None


def _split(text: str) -> list[str]:
    text = " ".join(text.replace("\x00", " ").split())
    if len(text) <= PASSAGE_CHARS:
        return [text] if text else []
    return [
        text[i : i + PASSAGE_CHARS] for i in range(0, len(text) - PASSAGE_CHARS + PASSAGE_STEP, PASSAGE_STEP)
    ]


def add_document(user, name: str, content: bytes) -> Document:
    if len(content) > MAX_BYTES:
        raise DocumentError("El archivo supera 10 MB.")
    digest = hashlib.sha256(content).hexdigest()
    mine = Document.objects.filter(owner=user)
    if mine.filter(sha256=digest).exists():
        raise DocumentError("Ese documento ya está cargado.")
    if mine.count() >= MAX_DOCUMENTS:
        raise DocumentError(f"Ya tienes {MAX_DOCUMENTS} documentos; borra alguno primero.")
    pages = _pages(name, content)
    if sum(len(p) for p in pages) > MAX_TEXT:
        raise DocumentError("El documento tiene demasiado texto.")
    passages = [(number, text) for number, page in enumerate(pages, 1) for text in _split(page)]
    if not passages:
        raise DocumentError("No tiene texto que se pueda leer; puede ser un escaneo.")
    empty = sum(not p.strip() for p in pages)
    with transaction.atomic():
        doc = Document.objects.create(
            owner=user, name=name[:200], sha256=digest, pages=len(pages), pages_without_text=empty
        )
        DocumentPassage.objects.bulk_create(
            [DocumentPassage(document=doc, page=p, text=t) for p, t in passages], batch_size=500
        )
    return doc


def missing_words(query: str, passages: list[dict]) -> list[str]:
    """Palabras de la pregunta que no están en los fragmentos, ni ellas ni su equivalente en inglés."""
    present = {w for p in passages for w in tokens(p["text"])}
    asked = dict.fromkeys(tokens(query))
    return [w for w in asked if not present & {w, *(_singular(o) for o in GLOSSARY.get(w, ()))}]


def search(user, query: str) -> list[dict]:
    """Fragmentos más parecidos a la pregunta. Vacío si ninguna palabra coincide."""
    wanted = {}
    for word in tokens(query):
        wanted[word] = 1.0
        for other in GLOSSARY.get(word, ()):
            wanted.setdefault(_singular(other), 0.8)
    if not wanted:
        return []
    rows = DocumentPassage.objects.filter(document__owner=user).values_list(
        "id", "document_id", "document__name", "page", "text"
    )
    found, lengths, df = [], 0, Counter()
    total = 0
    for row in rows.iterator():
        words = tokens(row[4])
        total += 1
        lengths += len(words)
        hits = Counter(w for w in words if w in wanted)
        if hits:
            df.update(hits.keys())
            found.append((row, len(words), hits))
    if not found:
        return []
    average = lengths / total

    def score(size, hits):
        return sum(
            wanted[w]
            * math.log(1 + (total - df[w] + 0.5) / (df[w] + 0.5))
            * n * 2.2 / (n + 1.2 * (0.25 + 0.75 * size / average))
            for w, n in hits.items()
        )  # fmt: skip

    ranked = sorted(((score(size, hits), row) for row, size, hits in found), key=lambda r: (-r[0], r[1][0]))
    out, used = [], Counter()
    for _, (_, doc_id, name, page, text) in ranked:
        if used[(doc_id, page)] >= MAX_PER_DOCUMENT_PAGE:
            continue
        used[(doc_id, page)] += 1
        out.append({"document": name, "page": page, "text": text})
        if len(out) == MAX_RESULTS:
            break
    return out
