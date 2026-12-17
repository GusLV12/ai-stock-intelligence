"""Arma el libro desde los estados de cuenta de GBM/DriveWealth, que son la fuente de información.

Posiciones al inicio del primer estado = posiciones de cierre de ese mes − operaciones del mes (por fecha de
operación: el estado incluye en sus posiciones lo operado el último día aunque liquide después). Encima se anexan
las operaciones, dividendos y depósitos reales. Los saldos de apertura anteriores se revierten (no se borran).

Todo o nada: si los meses no encadenan, algo no cabe en el libro o el resultado no coincide con el último
estado, no se guarda ningún cambio. La vista previa ejecuta exactamente lo mismo y lo deshace.
"""

import hashlib
import io
import re
import sqlite3
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from itertools import pairwise
from pathlib import Path

from django.conf import settings
from django.db import connection, transaction
from django.utils import timezone
from pypdf import PdfReader

from modules.accounts.models import InvestmentAccount
from modules.instruments.models import InstrumentIdentifier
from modules.portfolio.models import StockSplit, Transaction
from modules.portfolio.services import get_position, record_buy, reverse_transaction

from .drivewealth_ledger import SOURCE, classify_events, collect_events, read_documents
from .models import ImportBatch, ImportRow
from .services import ImportError_, confirm_import
from .snapshots import GBM_QUANTITY_SCALE, _find_instrument, create_instrument_for

ZERO = Decimal(0)
TOLERANCE = Decimal("0.0001")
SWEEP = "DWBDS"  # efectivo en barrido: no es una posición
HOLDING = re.compile(
    r"^\s*.+?\s{2,}(?P<t>[A-Z][A-Z0-9.\-]{0,9})\s{2,}(?P<q>[\d,]+\.\d+|\d+)\s{2,}\$?(?P<unit>[\d,]+\.\d+)\s+"
    r"\$?(?P<total>[\d,]+\.\d+)"
)
PERIOD = re.compile(r"([A-Z][a-z]+) 01, (\d{4})\s*-\s*[A-Z][a-z]+ \d{2}, \d{4}")


def _number(text: str) -> Decimal:
    return Decimal(text.replace(",", ""))


def parse_statement(lines: list[str]) -> tuple[date, dict]:
    """(primer día del periodo, {emisora: (títulos, costo unitario, costo total)}) de un estado de cuenta."""
    period, holdings, inside = None, {}, False
    for line in lines:
        if period is None and (found := PERIOD.search(line)):
            period = datetime.strptime(f"{found[1]} {found[2]}", "%B %Y").date()
        if line.strip() == "HOLDINGS":
            inside = True
        elif inside and (row := HOLDING.match(line)) and row["t"] != SWEEP:
            holdings[row["t"]] = (_number(row["q"]), _number(row["unit"]), _number(row["total"]))
    if period is None or not inside:
        raise ImportError_("Un estado de cuenta no trae periodo o posiciones legibles.")
    return period, holdings


def read_statement(content: bytes) -> tuple[date, dict]:
    reader = PdfReader(io.BytesIO(content))
    lines = [
        line
        for page in reader.pages
        for line in (page.extract_text(extraction_mode="layout") or "").splitlines()
    ]
    return parse_statement(lines)


def _next_month(day: date) -> date:
    return (day.replace(day=28) + timedelta(days=4)).replace(day=1)


def _net(trades: list[dict]) -> dict:
    out: dict[str, Decimal] = {}
    for e in trades:
        sign = 1 if e["operation"] == "BUY" else -1
        out[e["ticker"]] = out.get(e["ticker"], ZERO) + sign * Decimal(e["quantity"])
    return out


def _mismatches(left: dict, right: dict) -> list[str]:
    return sorted(
        t for t in set(left) | set(right) if abs(left.get(t, ZERO) - right.get(t, ZERO)) > TOLERANCE
    )


def _sources(files: list[tuple[str, bytes]]):
    docs, summary = read_documents(files)
    by_name = dict(files)
    months: dict[date, dict] = {}
    for doc in docs:
        if doc["type"] != "statement":
            continue
        period, holdings = read_statement(by_name[doc["name"]])
        if period in months and months[period] != holdings:
            raise ImportError_(f"Hay dos estados distintos de {period:%m/%Y}.")
        months[period] = holdings
    if not months:
        raise ImportError_("Se necesita al menos un estado de cuenta (los archivos «Stmt_»).")
    ordered = sorted(months)
    for previous, current in pairwise(ordered):
        if _next_month(previous) != current:
            raise ImportError_(
                f"Falta el estado de {_next_month(previous):%m/%Y}: los meses deben ser seguidos."
            )
    events = collect_events(docs)
    return docs, summary, months, ordered, events


def _check_chain(months, ordered, trades) -> None:
    for previous, current in pairwise(ordered):
        start, end = current.isoformat(), _next_month(current).isoformat()
        calculated = {t: v[0] for t, v in months[previous].items()}
        for ticker, change in _net([e for e in trades if start <= e["trade_date"] < end]).items():
            calculated[ticker] = calculated.get(ticker, ZERO) + change
        bad = _mismatches(calculated, {t: v[0] for t, v in months[current].items()})
        if bad:
            raise ImportError_(
                f"El estado de {current:%m/%Y} no cuadra con el anterior en: {', '.join(bad)}."
            )


def _opening_positions(holdings, month_trades):
    """[(emisora, títulos, costo total, cómo se obtuvo el costo)] al inicio del primer mes."""
    net = _net(month_trades)
    out = []
    for ticker in sorted(set(holdings) | set(net)):
        end_qty, unit, total = holdings.get(ticker, (ZERO, ZERO, ZERO))
        qty = end_qty - net.get(ticker, ZERO)
        if qty < -TOLERANCE:
            raise ImportError_(f"{ticker}: las operaciones del primer mes no cuadran con sus posiciones.")
        if qty <= TOLERANCE:
            continue
        mine = [e for e in month_trades if e["ticker"] == ticker]
        bought = sum(
            (
                Decimal(e["quantity"]) * Decimal(e["price"]) + Decimal(e["fees"])
                for e in mine
                if e["operation"] == "BUY"
            ),
            ZERO,
        )
        sold = [e for e in mine if e["operation"] == "SELL"]
        if ticker in holdings and not sold and total - bought > 0:
            cost, basis = total - bought, "costo total del estado menos compras del mes"
        elif ticker in holdings:
            cost, basis = qty * unit, "costo unitario del estado"
        else:
            cost, basis = qty * Decimal(sold[0]["price"]), "sin costo conocido: precio de su venta"
        out.append((ticker, qty.quantize(Decimal("1e-8")), cost, basis))
    return out


def _ledger_positions(account) -> dict:
    out = {}
    ids = Transaction.objects.filter(account=account).values_list("instrument_id", flat=True).distinct()
    tickers = dict(
        InstrumentIdentifier.objects.filter(kind="TICKER", instrument_id__in=ids).values_list(
            "instrument_id", "value"
        )
    )
    for identifier in InstrumentIdentifier.objects.filter(kind="TICKER", instrument_id__in=ids):
        quantity = get_position(account, identifier.instrument).quantity
        if quantity > 0:
            out[tickers[identifier.instrument_id].upper()] = quantity
    return out


def _check_ledger_is_replaceable(account) -> None:
    confirmed = Transaction.objects.filter(account=account, status=Transaction.Status.CONFIRMED)
    if confirmed.exclude(origin="OPENING").exists():
        raise ImportError_(
            "El libro ya tiene operaciones además de los saldos de apertura; revísalas en Movimientos antes."
        )
    if StockSplit.objects.filter(account=account, status=Transaction.Status.CONFIRMED).exists():
        raise ImportError_("Hay splits registrados; no se puede reconstruir el libro.")


def _build(account, files) -> dict:
    docs, summary, months, ordered, events = _sources(files)
    start = ordered[0]
    events = [e for e in events if e["trade_date"] >= start.isoformat() and e.get("ticker") != SWEEP]
    trades = [e for e in events if e["kind"] == "TRADE"]
    _check_chain(months, ordered, trades)
    first_end = _next_month(start).isoformat()
    openings = _opening_positions(months[start], [e for e in trades if e["trade_date"] < first_end])

    _check_ledger_is_replaceable(account)
    previous = list(
        Transaction.objects.filter(account=account, status=Transaction.Status.CONFIRMED).order_by("-id")
    )
    for tx in previous:
        reverse_transaction(tx)

    anchor_at = datetime.combine(start - timedelta(days=1), time(20), UTC)
    for ticker, quantity, cost, _basis in openings:
        ins = _find_instrument(ticker) or create_instrument_for(ticker)
        if ins.quantity_scale < GBM_QUANTITY_SCALE:
            ins.quantity_scale = GBM_QUANTITY_SCALE
            ins.save(update_fields=["quantity_scale"])
        record_buy(
            account=account, instrument=ins, quantity=quantity, price=(cost / quantity).quantize(Decimal("1e-10")),
            executed_at=anchor_at, origin="OPENING",
        )  # fmt: skip

    rows = classify_events(account, events)
    blocked = [r for r in rows if r["status"] == ImportRow.Status.DISCREPANCY]
    if blocked:
        detail = "; ".join(
            f"{r['event']['ticker']} {r['event']['trade_date']}: {r['errors'][0]}" for r in blocked[:3]
        )
        raise ImportError_(f"{len(blocked)} operación(es) no caben en el libro. {detail}")
    digest = hashlib.sha256("|".join(sorted(d["sha256"] for d in summary)).encode()).hexdigest()
    batch = ImportBatch.objects.create(
        account=account, source=SOURCE, filename=f"Libro desde el estado de {start:%m/%Y}",
        file_sha256=hashlib.sha256(f"ancla|{digest}|{timezone.now().isoformat()}".encode()).hexdigest(),
        adapter_version="ancla1",
    )  # fmt: skip
    ImportRow.objects.bulk_create(
        ImportRow(
            batch=batch, row_number=i, raw={"ticker": r["event"]["ticker"] or "", **r["event"]},
            normalized={**r["event"], "replaces": r["replaces"]},
            fingerprint=hashlib.sha256(r["event"]["reference"].encode()).hexdigest(),
            status=r["status"], errors=r["errors"],
        )
        for i, r in enumerate(rows, start=2)
    )  # fmt: skip
    result = confirm_import(batch)

    last = ordered[-1]
    end = _next_month(last).isoformat()
    expected = {t: v[0] for t, v in months[last].items()}
    for ticker, change in _net([e for e in trades if e["trade_date"] >= end]).items():
        expected[ticker] = expected.get(ticker, ZERO) + change
    positions = _ledger_positions(account)
    bad = _mismatches(positions, {t: q for t, q in expected.items() if q > TOLERANCE})
    if bad:
        raise ImportError_(
            f"El libro no coincide con el último estado en: {', '.join(bad)}. No se guardó nada."
        )
    return {
        "from": start.isoformat(),
        "to": (_next_month(last) - timedelta(days=1)).isoformat(),
        "openings": [
            {"ticker": t, "quantity": str(q), "cost_basis": str(c.quantize(Decimal("0.01"))), "basis": b}
            for t, q, c, b in openings
        ],
        "replaced_openings": len(previous),
        "trades": result["created"],
        "cash_events": result["cash_events"],
        "already_in_ledger": result["skipped_duplicates"],
        "positions": len(positions),
        "documents": len(docs),
        "unreadable": [s["name"] for s in summary if "error" in s],
    }


def _backup_database() -> str | None:
    """Copia la base SQLite a infra/backups antes de reescribir el libro (ignorada por git)."""
    name = str(connection.settings_dict["NAME"])
    if connection.vendor != "sqlite" or "memory" in name or not Path(name).is_file():
        return None
    folder = Path(settings.BASE_DIR).parents[1] / "infra" / "backups"
    if Path(name).resolve().parent != Path(settings.BASE_DIR).resolve() or not folder.is_dir():
        folder = Path(name).parent
    target = folder / f"db-{timezone.now():%Y%m%d-%H%M%S}-antes-de-reconstruir.sqlite3"
    source, copy = sqlite3.connect(name), sqlite3.connect(target)
    try:
        source.backup(copy)
    finally:
        copy.close()
        source.close()
    return target.name


def statement_history(account: InvestmentAccount, files: list[tuple[str, bytes]], *, apply: bool) -> dict:
    if account.broker != InvestmentAccount.Broker.GBM_USA:
        raise ImportError_("Esto solo aplica a cuentas de GBM Trading USA.")
    backup = _backup_database() if apply else None
    with transaction.atomic():
        result = _build(account, files)
        if not apply:
            transaction.set_rollback(True)
    return {**result, "applied": apply, "backup": backup}
