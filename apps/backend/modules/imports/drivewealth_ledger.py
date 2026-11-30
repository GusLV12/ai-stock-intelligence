"""Anexa al libro las operaciones, dividendos y depósitos leídos de los PDF de DriveWealth.

Flujo: vista previa (crea un lote PREVIEW con una fila por evento y su estado) -> confirmar (transaccional).
Reglas para no duplicar ni inventar:
* Una confirmación y un estado de cuenta que describen la misma operación se anexan una sola vez
  (se prefiere la confirmación, que trae la comisión desglosada). Ejecuciones idénticas dentro de un mismo
  documento SÍ son distintas (se cuentan como multiconjunto).
* Cada evento lleva una referencia estable (`DW-…`) que no depende del documento de origen; reimportar no duplica.
* Las operaciones anteriores al saldo de apertura ya están incluidas en las cantidades del libro: se muestran
  (COVERED) pero no se anexan. Los dividendos y depósitos sí, porque no afectan las cantidades.
* Si el libro tiene movimientos ESTIMADOS de un reporte XLSX (origen SNAPSHOT) y los PDF los explican con
  exactitud, se revierten y se reemplazan por los reales.
"""

import hashlib
from collections import defaultdict
from datetime import datetime, time
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.db import transaction as db_transaction

from modules.accounts.models import InvestmentAccount
from modules.portfolio.models import CashEvent, Transaction
from modules.portfolio.services import (
    LedgerError,
    record_buy,
    record_cash_event,
    record_sell,
    reverse_transaction,
)

from .drivewealth import preview_drivewealth
from .models import ImportBatch, ImportRow
from .services import ImportError_
from .snapshots import GBM_QUANTITY_SCALE, _find_instrument, create_instrument_for

NY = ZoneInfo("America/New_York")
SOURCE = "DRIVEWEALTH_PDF"
ZERO = Decimal(0)
Q8 = Decimal("1e-8")
MONEY = Decimal("1e-10")
REPLACE_TOLERANCE = Decimal("0.0000001")
CASH_KINDS = {"DIV": "DIVIDEND", "DIVNRA": "WITHHOLDING", "CDEP": "DEPOSIT"}
TRADES = ("BUY", "SELL")


def _executed_at(trade_date: str, execution_time: str | None) -> tuple[datetime, bool]:
    """Hora de Nueva York -> UTC. Sin hora de ejecución se usa el mediodía (y se marca como inferida)."""
    day = datetime.fromisoformat(trade_date).date()
    for fmt in ("%I:%M:%S %p", "%I:%M %p"):
        try:
            clock = datetime.strptime((execution_time or "").strip(), fmt).time()
            return datetime.combine(day, clock, NY).astimezone(ZoneInfo("UTC")), False
        except ValueError:
            continue
    return datetime.combine(day, time(12), NY).astimezone(ZoneInfo("UTC")), True


def _d(value) -> Decimal:
    return Decimal(value) if value not in (None, "") else ZERO


def _confirmation_fees(row: dict) -> Decimal:
    total = _d(row.get("commission")) + _d(row.get("transaction_fee")) + _d(row.get("other_fees_credits"))
    return max(total, ZERO).quantize(MONEY)


def _statement_fees(row: dict) -> Decimal:
    """El importe del estado ya incluye la comisión: compra = principal + costo, venta = principal − costo."""
    principal = _d(row["quantity"]) * _d(row["price"])
    amount = abs(_d(row["amount"]))
    cost = amount - principal if row["operation"] == "BUY" else principal - amount
    return max(cost, ZERO).quantize(MONEY)


def _reference(key: tuple, occurrence: int) -> str:
    raw = "|".join(str(part) for part in (*key, occurrence))
    return "DW-" + hashlib.sha1(raw.encode()).hexdigest()[:24]


def _trade_key(row: dict) -> tuple:
    return (row["trade_date"], row["operation"], row["ticker"], str(_d(row["quantity"]).quantize(Q8)))


def _cash_key(row: dict) -> tuple:
    return (row["trade_date"], row["operation"], row["ticker"] or "", str(abs(_d(row["amount"]))))


def collect_events(documents: list[dict]) -> list[dict]:
    """documents: [{'name', 'type': 'confirmation'|'statement', 'rows': [...]}]. Devuelve eventos sin duplicar."""
    per_doc: dict[str, dict[tuple, list]] = {
        "confirmation": defaultdict(list),
        "statement": defaultdict(list),
    }
    for index, doc in enumerate(documents):
        local: dict[tuple, list] = defaultdict(list)
        for row in doc["rows"]:
            if row["operation"] in TRADES:
                local[("T", *_trade_key(row))].append({**row, "document": doc["name"]})
            elif row["operation"] in CASH_KINDS and abs(_d(row["amount"])) > 0:
                local[("C", *_cash_key(row))].append({**row, "document": doc["name"]})
        for key, rows in local.items():
            # El mismo evento en dos PDF distintos es el mismo evento: se queda el documento que más filas trae.
            best = per_doc[doc["type"]][key]
            if len(rows) > len(best):
                per_doc[doc["type"]][key] = rows
    events = []
    for key in sorted(set(per_doc["confirmation"]) | set(per_doc["statement"])):
        conf, stmt = per_doc["confirmation"].get(key, []), per_doc["statement"].get(key, [])
        chosen = conf + stmt[len(conf) :]  # confirmaciones primero; el estado solo aporta lo que les falta
        for occurrence, row in enumerate(chosen):
            events.append(
                _event(
                    key[0],
                    key[1:],
                    row,
                    occurrence,
                    "confirmation" if occurrence < len(conf) else "statement",
                )
            )
    events.sort(key=lambda e: (e["executed_at"], e["reference"]))
    return events


def _event(kind: str, key: tuple, row: dict, occurrence: int, source: str) -> dict:
    if kind == "C":
        executed, inferred = _executed_at(row["trade_date"], None)
        return {
            "kind": "CASH", "operation": row["operation"], "cash_kind": CASH_KINDS[row["operation"]],
            "ticker": row["ticker"], "amount": str(abs(_d(row["amount"]))), "currency": row["currency"],
            "executed_at": executed.isoformat(), "trade_date": row["trade_date"], "source": source,
            "document": row["document"], "time_inferred": inferred, "reference": _reference(("C", *key), occurrence),
        }  # fmt: skip
    executed, inferred = _executed_at(row["trade_date"], row.get("execution_time"))
    fees = _confirmation_fees(row) if source == "confirmation" else _statement_fees(row)
    return {
        "kind": "TRADE", "operation": row["operation"], "ticker": row["ticker"],
        "quantity": str(_d(row["quantity"]).quantize(Q8)), "price": str(_d(row["price"])),
        "fees": str(fees), "currency": row.get("currency") or "USD", "executed_at": executed.isoformat(),
        "trade_date": row["trade_date"], "source": source, "document": row["document"],
        "time_inferred": inferred, "reference": _reference(("T", *key), occurrence),
    }  # fmt: skip


def read_documents(files: list[tuple[str, bytes]]) -> tuple[list[dict], list[dict]]:
    """Lee los PDF. Devuelve (documentos útiles, resumen por archivo)."""
    docs, summary, seen = [], [], {}
    for name, content in files:
        sha = hashlib.sha256(content).hexdigest()
        info = {"name": name, "sha256": sha}
        if sha in seen:
            info["duplicate_of"] = seen[sha]
            summary.append(info)
            continue
        seen[sha] = name
        try:
            data = preview_drivewealth(content)
        except ImportError_ as exc:
            info["error"] = str(exc)
            summary.append(info)
            continue
        info.update(type=data["document_type"], rows=len(data["rows"]), warnings=len(data["warnings"]))
        summary.append(info)
        docs.append({"name": name, "type": data["document_type"], "rows": data["rows"]})
    return docs, summary


# --- clasificación contra el libro ---------------------------------------------------------------


def _existing_references(account) -> set[str]:
    refs = set(
        Transaction.objects.filter(account=account, broker_reference__startswith="DW-").values_list(
            "broker_reference", flat=True
        )
    )
    refs |= set(
        CashEvent.objects.filter(account=account, broker_reference__startswith="DW-").values_list(
            "broker_reference", flat=True
        )
    )
    return refs


def _signed(operation: str, quantity: Decimal) -> Decimal:
    return quantity if operation == "BUY" else -quantity


def classify_events(account: InvestmentAccount, events: list[dict]) -> list[dict]:
    """Devuelve filas {'event', 'status', 'errors', 'replaces'}; no escribe nada."""
    existing = _existing_references(account)
    confirmed = Transaction.objects.filter(account=account, status=Transaction.Status.CONFIRMED)
    cover = confirmed.filter(origin__in=["OPENING", "SNAPSHOT"]).order_by("-executed_at").first()
    cover_at = cover.executed_at if cover else None

    by_ticker: dict[str, list[dict]] = defaultdict(list)
    for event in events:
        if event["kind"] == "TRADE":
            by_ticker[event["ticker"]].append(event)

    verdict: dict[str, tuple[str, str, list[int]]] = {}  # referencia -> (estado, mensaje, ids a reemplazar)
    for ticker, trade_events in by_ticker.items():
        ins = _find_instrument(ticker)
        txs = list(confirmed.filter(instrument=ins)) if ins else []
        opening = max((t.executed_at for t in txs if t.origin == "OPENING"), default=None)
        estimated = [t for t in txs if t.origin == "SNAPSHOT"]
        est_last = max((t.executed_at for t in estimated), default=None)
        for event in trade_events:
            at = datetime.fromisoformat(event["executed_at"])
            if event["reference"] in existing:
                verdict[event["reference"]] = ("DUPLICATE", "Ya anexada al libro.", [])
            elif opening and at <= opening:
                verdict[event["reference"]] = (
                    "COVERED",
                    f"Ya incluida en el saldo de apertura del {opening.date()}: no se anexa.",
                    [],
                )
        pending = [e for e in trade_events if e["reference"] not in verdict]
        if not pending:
            continue
        in_window = [e for e in pending if est_last and datetime.fromisoformat(e["executed_at"]) <= est_last]
        after = [e for e in pending if e not in in_window]
        if in_window:
            net_pdf = sum((_signed(e["operation"], Decimal(e["quantity"])) for e in in_window), ZERO)
            net_est = sum(
                (_signed(t.operation, t.quantity) for t in estimated if t.executed_at <= est_last), ZERO
            )
            if abs(net_pdf - net_est) <= REPLACE_TOLERANCE:
                ids = [t.id for t in estimated]
                for e in in_window:
                    verdict[e["reference"]] = (
                        "VALID",
                        "Reemplaza lo estimado del reporte con el dato real.",
                        ids,
                    )
            else:
                for e in in_window:
                    verdict[e["reference"]] = (
                        "COVERED",
                        f"No concilia con lo estimado del reporte (PDF {net_pdf:+f} vs reporte {net_est:+f}); no se anexa.",
                        [],
                    )
        if not after:
            continue
        if ins is None or (not txs):
            # Emisora sin presencia en el libro: solo se anexa si su historial en los PDF cierra completo.
            before_cover = [
                e for e in after if cover_at and datetime.fromisoformat(e["executed_at"]) <= cover_at
            ]
            later = [e for e in after if e not in before_cover]
            if before_cover and not _closes_cleanly(before_cover):
                for e in before_cover:
                    verdict[e["reference"]] = (
                        "COVERED",
                        "Historial incompleto de esta emisora en los PDF (no cierra en cero); no se anexa.",
                        [],
                    )
            else:
                for e in before_cover:
                    verdict[e["reference"]] = ("VALID", "Operación histórica cerrada.", [])
            for e in later:
                verdict[e["reference"]] = ("VALID", "", [])
        else:
            for e in after:
                verdict[e["reference"]] = ("VALID", "", [])

    rows = []
    for event in events:
        if event["kind"] == "CASH":
            if event["reference"] in existing:
                status, message, replaces = "DUPLICATE", "Ya anexado al libro.", []
            else:
                status, message, replaces = "VALID", "", []
        else:
            status, message, replaces = verdict[event["reference"]]
        rows.append(
            {"event": event, "status": status, "errors": [message] if message else [], "replaces": replaces}
        )
    return rows


def _closes_cleanly(events: list[dict]) -> bool:
    """El historial de una emisora ajena al libro solo se anexa si nunca vende de más y termina en cero."""
    running = ZERO
    for e in sorted(events, key=lambda e: e["executed_at"]):
        running += _signed(e["operation"], Decimal(e["quantity"]))
        if running < -REPLACE_TOLERANCE:
            return False
    return abs(running) <= REPLACE_TOLERANCE


# --- lote: vista previa y confirmación -----------------------------------------------------------


def preview_drivewealth_batch(
    account: InvestmentAccount, files: list[tuple[str, bytes]]
) -> tuple[ImportBatch, list[dict]]:
    if account.broker != InvestmentAccount.Broker.GBM_USA:
        raise ImportError_("Este formato solo aplica a cuentas de GBM Trading USA.")
    docs, summary = read_documents(files)
    if not docs:
        raise ImportError_("Ningún archivo es un PDF de DriveWealth legible.")
    combined = hashlib.sha256(
        "|".join(sorted(d["sha256"] for d in summary if "type" in d)).encode()
    ).hexdigest()
    existing = ImportBatch.objects.filter(account=account, file_sha256=combined).first()
    if existing is not None:
        if existing.status == ImportBatch.Status.PREVIEW:
            return existing, summary
        raise ImportError_("Este conjunto de PDF ya fue anexado a esta cuenta.")
    rows = classify_events(account, collect_events(docs))
    names = ", ".join(d["name"] for d in docs)
    with db_transaction.atomic():
        batch = ImportBatch.objects.create(
            account=account, source=SOURCE, filename=names[:255], file_sha256=combined, adapter_version="dw1"
        )
        ImportRow.objects.bulk_create(
            ImportRow(
                batch=batch, row_number=i, raw={"ticker": r["event"]["ticker"] or "", **r["event"]},
                normalized={**r["event"], "replaces": r["replaces"]},
                fingerprint=hashlib.sha256(r["event"]["reference"].encode()).hexdigest(),
                status=r["status"], errors=r["errors"],
            )
            for i, r in enumerate(rows, start=2)
        )  # fmt: skip
    return batch, summary


def _instrument_for(ticker: str):
    ins = _find_instrument(ticker)
    if ins is None:
        return create_instrument_for(ticker)
    if ins.quantity_scale < GBM_QUANTITY_SCALE:
        ins.quantity_scale = GBM_QUANTITY_SCALE
        ins.save(update_fields=["quantity_scale"])
    return ins


def confirm_drivewealth(batch: ImportBatch) -> dict:
    """Se llama dentro de la transacción de `confirm_import` (el lote ya está bloqueado)."""
    S = ImportRow.Status
    account = batch.account
    existing = _existing_references(account)
    rows = list(batch.rows.all())
    todo = [r for r in rows if r.status == S.VALID]
    result = {
        "created": 0,
        "cash_events": 0,
        "replaced": 0,
        "covered": 0,
        "linked": 0,
        "skipped_duplicates": 0,
    }

    replace_ids = sorted({i for r in todo for i in r.normalized.get("replaces", [])})
    if replace_ids:
        victims = list(Transaction.objects.filter(pk__in=replace_ids).order_by("-executed_at", "-id"))
        for tx in victims:
            if tx.status != Transaction.Status.CONFIRMED:
                continue
            try:
                reverse_transaction(tx)
            except LedgerError as exc:
                raise ImportError_(f"No se pudo reemplazar el movimiento estimado {tx.id}: {exc}") from exc
            result["replaced"] += 1

    todo.sort(key=lambda r: (r.normalized["executed_at"], r.row_number))
    for row in todo:
        n = row.normalized
        if n["reference"] in existing:
            row.status, row.errors = S.DUPLICATE, ["Ya anexada al libro."]
            row.save(update_fields=["status", "errors"])
            continue
        at = datetime.fromisoformat(n["executed_at"])
        try:
            if n["kind"] == "CASH":
                ins = _instrument_for(n["ticker"]) if n["ticker"] else None
                event = record_cash_event(
                    account=account, kind=n["cash_kind"], amount=Decimal(n["amount"]), occurred_at=at,
                    currency=n["currency"], instrument=ins, broker_reference=n["reference"], origin="IMPORT",
                )  # fmt: skip
                row.cash_event = event
                result["cash_events"] += 1
            else:
                ins = _instrument_for(n["ticker"])
                fn = record_buy if n["operation"] == "BUY" else record_sell
                tx = fn(
                    account=account, instrument=ins, quantity=Decimal(n["quantity"]), price=Decimal(n["price"]),
                    fees=Decimal(n["fees"]), currency=n["currency"], executed_at=at,
                    broker_reference=n["reference"], origin="IMPORT",
                )  # fmt: skip
                row.transaction = tx
                result["created"] += 1
        except LedgerError as exc:
            raise ImportError_(f"{n['operation']} {n['ticker']} del {n['trade_date']}: {exc}") from exc
        existing.add(n["reference"])
        row.status = S.CONFIRMED
        row.save(update_fields=["status", "transaction", "cash_event"])
    result["covered"] = sum(1 for r in rows if r.status == S.COVERED)
    result["skipped_duplicates"] = sum(1 for r in rows if r.status == S.DUPLICATE)
    return result
