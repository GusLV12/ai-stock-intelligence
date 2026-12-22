"""Composición de los fondos: cuánto de cada empresa se tiene directamente y dentro de los fondos (plan 8.3).

La app no descarga composiciones: usa el archivo que publica la emisora del fondo y que sube el usuario. Lo que el
archivo no identifica (efectivo, futuros, símbolos vacíos) no se reparte: queda como «sin identificar».
"""

import csv
import io
import re
import unicodedata
from collections import defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation
from zipfile import ZipFile

from openpyxl import load_workbook

from modules.instruments.known import METAL_FUNDS

ZERO = Decimal(0)
HUNDRED = Decimal(100)
MAX_ROWS = 15_000
MAX_COLUMNS = 64
HEADER_ROWS = 60  # los archivos traen antes el nombre del fondo, la fecha y avisos
STALE_DAYS = 120
TOP = 25
NOTE = (
    "Los fondos se muestran sin desglosar. Para ver qué empresas contienen, sube el archivo de composición "
    "que publica la emisora de cada fondo."
)
TICKERS = ("ticker", "symbol", "simbolo", "holdingticker", "tickersymbol", "emisora", "clave")
NAMES = ("name", "holdingname", "holdings", "holding", "securityname", "description", "company", "nombre")
WEIGHTS = (
    "weight",
    "weights",
    "weighting",
    "offund",
    "offunds",
    "ofnetassets",
    "ofassets",
    "peso",
    "marketvalueweight",
)


class CompositionError(ValueError):
    """El archivo no se puede usar; el mensaje se muestra tal cual."""


def symbol(text) -> str:
    """BRK.B, BRK/B y BRK-B son la misma emisora."""
    return re.sub(r"[./\s]+", "-", str(text or "").strip().upper())


def _header(cell) -> str:
    plain = unicodedata.normalize("NFKD", str(cell or "")).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z]", "", plain.lower())


def _column(header: list[str], names: tuple) -> int | None:
    return next((header.index(n) for n in names if n in header), None)


def _number(cell) -> tuple[Decimal | None, bool]:
    """(valor, traía el signo de porcentaje)."""
    if isinstance(cell, bool) or cell is None:
        return None, False
    text = str(cell).strip()
    try:
        value = Decimal(text.rstrip("%").strip().replace(",", ""))
    except InvalidOperation:
        return None, False
    return (value, text.endswith("%")) if value.is_finite() else (None, False)


def parse_rows(table: list[list]) -> tuple[list[dict], Decimal]:
    """Filas crudas -> ([{ticker, name, weight}], suma de pesos). El peso queda como fracción del fondo."""
    for index, row in enumerate(table[:HEADER_ROWS]):
        header = [_header(c) for c in row]
        t, w = _column(header, TICKERS), _column(header, WEIGHTS)
        if t is not None and w is not None:
            break
    else:
        raise CompositionError(
            "No encontré las columnas de símbolo y peso. El archivo debe traer encabezados como «Ticker» y «Weight (%)»."
        )
    n = _column(header, NAMES)
    found, percent, total = {}, False, ZERO
    for row in table[index + 1 :]:
        if len(row) <= max(t, w):
            continue
        weight, marked = _number(row[w])
        if weight is None:
            continue
        percent = percent or marked
        if weight <= 0:  # derivados y ajustes: no son una empresa que se posea
            continue
        code = symbol(row[t])
        name = str(row[n] or "").strip()[:120] if n is not None and n < len(row) else ""
        if name.lower().startswith("total") or code.startswith("TOTAL"):
            continue
        total += weight
        if not re.fullmatch(r"[A-Z0-9][A-Z0-9-]{0,14}", code) or code in ("CASH", "USD", "N-A", "NA"):
            continue
        item = found.setdefault(code, {"ticker": code, "name": name, "weight": ZERO})
        item["weight"] += weight
    if not found:
        raise CompositionError("El archivo no trae ninguna empresa con símbolo y peso.")
    # Excel guarda 7.12 % como 0.0712: si todo suma cerca de 1 y nada trae «%», ya son fracciones.
    scale = Decimal(1) if not percent and total <= Decimal("1.03") else HUNDRED
    total /= scale
    if total > Decimal("1.03"):
        raise CompositionError(
            f"Los pesos suman {total * HUNDRED:.1f} %: el archivo trae más de un fondo o fecha."
        )
    rows = sorted(found.values(), key=lambda r: (-r["weight"], r["ticker"]))
    return [{**r, "weight": str((r["weight"] / scale).normalize())} for r in rows], total


def read_table(filename: str, content: bytes) -> list[list]:
    name = filename.lower()
    if name.endswith(".csv"):
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = content.decode("cp1252", errors="replace")
        try:
            sample = text[:20_000]
            delimiter = max(",;\t", key=sample.count)
            table = [row[:MAX_COLUMNS] for row in csv.reader(io.StringIO(text), delimiter=delimiter)]
        except csv.Error as exc:
            raise CompositionError("No se pudo leer el CSV.") from exc
    elif name.endswith(".xlsx"):
        try:
            with ZipFile(io.BytesIO(content)) as archive:
                if sum(item.file_size for item in archive.infolist()) > 40 * 1024 * 1024:
                    raise CompositionError("El contenido descomprimido del Excel supera 40 MB.")
            book = load_workbook(io.BytesIO(content), read_only=True, data_only=True, keep_links=False)
            try:
                rows = book.worksheets[0].iter_rows(
                    max_col=MAX_COLUMNS, max_row=MAX_ROWS + 1, values_only=True
                )
                table = [list(row) for row in rows]
            finally:
                book.close()
        except CompositionError:
            raise
        except Exception as exc:  # openpyxl y ZIP lanzan excepciones distintas con archivos dañados
            raise CompositionError("No se pudo leer el Excel.") from exc
    else:
        raise CompositionError("Usa un archivo CSV o XLSX.")
    if len(table) > MAX_ROWS:
        raise CompositionError(f"El archivo supera {MAX_ROWS} filas.")
    return table


def parse_file(filename: str, content: bytes) -> tuple[list[dict], Decimal]:
    return parse_rows(read_table(filename, content))


def look_through(positions: list[dict], compositions: dict, today: date) -> dict:
    """`positions`: las de `exposure.analyze` (peso sobre el total). `compositions`: {instrument_id: composición}."""
    funds, indirect, inside, names = [], defaultdict(lambda: ZERO), defaultdict(set), {}
    metals = []
    for p in positions:
        if p["asset_class"] != "ETF":
            continue
        if symbol(p["ticker"]) in METAL_FUNDS:
            metals.append(p["ticker"])
            continue
        c = compositions.get(p["instrument_id"])
        fund = {
            "ticker": p["ticker"],
            "instrument_id": p["instrument_id"],
            "weight": p["weight"],
            "loaded": c is not None,
        }
        if c is not None:
            identified = ZERO
            for row in c.rows:
                weight = Decimal(row["weight"])
                identified += weight
                indirect[row["ticker"]] += p["weight"] * weight
                inside[row["ticker"]].add(p["ticker"])
                names.setdefault(row["ticker"], row["name"])
            age = (today - c.as_of).days
            fund.update(as_of=c.as_of, age_days=age, stale=age > STALE_DAYS, filename=c.filename,
                        companies=len(c.rows), identified=identified)  # fmt: skip
        funds.append(fund)
    out = {
        "available": bool(indirect),
        "note": NOTE if any(not f["loaded"] for f in funds) else None,
        "etf_positions": [p["ticker"] for p in positions if p["asset_class"] == "ETF"],
        "metal_funds": metals,
        "funds": funds,
    }
    if not indirect:
        return out
    direct = defaultdict(lambda: ZERO)
    for p in positions:
        if p["asset_class"] not in ("ETF", "CASH"):
            direct[symbol(p["ticker"])] += p["weight"]
    companies = [
        {
            "ticker": t,
            "name": names.get(t, ""),
            "direct": direct.get(t, ZERO),
            "indirect": indirect.get(t, ZERO),
            "total": direct.get(t, ZERO) + indirect.get(t, ZERO),
            "funds": sorted(inside.get(t, ())),
        }
        for t in {*direct, *indirect}
    ]
    companies.sort(key=lambda c: (-c["total"], c["ticker"]))
    out.update(
        companies=companies[:TOP],
        company_count=len(companies),
        overlap=[c["ticker"] for c in companies if c["direct"] > 0 and c["indirect"] > 0],
        overlap_weight=sum((c["indirect"] for c in companies if c["direct"] > 0), ZERO),
        unidentified=sum((f["weight"] * max(ZERO, 1 - f["identified"]) for f in funds if f["loaded"]), ZERO),
    )
    return out
