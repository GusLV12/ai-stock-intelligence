"""Anexa al libro las operaciones, dividendos, depósitos y retiros leídos de los PDF de DriveWealth.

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
from collections import Counter, defaultdict
from datetime import datetime, time
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.db import transaction as db_transaction
from django.db.models import Max

from modules.accounts.models import InvestmentAccount
from modules.portfolio.models import CashEvent, StockSplit, Transaction
from modules.portfolio.services import (
    LedgerError,
    record_buy,
    record_cash_event,
    record_sell,
    reverse_transaction,
)

from .drivewealth import preview_drivewealth
from .models import ImportBatch, ImportRow, PositionSnapshot
from .services import ImportError_
from .snapshots import GBM_QUANTITY_SCALE, _find_instrument, create_instrument_for

NY = ZoneInfo("America/New_York")
SOURCE = "DRIVEWEALTH_PDF"
ZERO = Decimal(0)
Q8 = Decimal("1e-8")
MONEY = Decimal("1e-10")
REPLACE_TOLERANCE = Decimal("0.0000001")
CASH_KINDS = {"DIV": "DIVIDEND", "DIVNRA": "WITHHOLDING", "CDEP": "DEPOSIT", "CSD": "WITHDRAWAL"}
TRADES = ("BUY", "SELL")


def _executed_at(trade_date: str, execution_time: str | None, operation: str = "") -> tuple[datetime, bool]:
    """Hora de Nueva York -> UTC. Sin hora de ejecución se marca como inferida: compras a mediodía y ventas
    al cierre, para que en un mismo día no se venda antes de comprar."""
    day = datetime.fromisoformat(trade_date).date()
    for fmt in ("%I:%M:%S %p", "%I:%M %p"):
        try:
            clock = datetime.strptime((execution_time or "").strip(), fmt).time()
            return datetime.combine(day, clock, NY).astimezone(ZoneInfo("UTC")), False
        except ValueError:
            continue
    clock = time(16) if operation == "SELL" else time(12)
    return datetime.combine(day, clock, NY).astimezone(ZoneInfo("UTC")), True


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
    return "DW-" + hashlib.sha1(raw.encode(), usedforsecurity=False).hexdigest()[:24]


def _trade_key(row: dict) -> tuple:
    # El precio (a 4 decimales, como lo informan estados y confirmaciones) distingue operaciones reales distintas.
    quantity = str(_d(row["quantity"]).quantize(Q8))
    price = str(_d(row["price"]).quantize(Decimal("0.0001")))
    return (row["trade_date"], row["operation"], row["ticker"], quantity, price)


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
    executed, inferred = _executed_at(row["trade_date"], row.get("execution_time"), row["operation"])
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
    """Devuelve filas {'event', 'status', 'errors', 'replaces'}; no escribe nada.

    VALID se anexa; DUPLICATE ya está; COVERED ya va incluida en el saldo de apertura; DISCREPANCY no se puede
    anexar sin romper el libro: se informa y queda pendiente, nunca se da por cubierta."""
    existing = _existing_references(account)
    confirmed = Transaction.objects.filter(account=account, status=Transaction.Status.CONFIRMED)
    cover = confirmed.filter(origin__in=["OPENING", "SNAPSHOT"]).order_by("-executed_at").first()
    cover_at = cover.executed_at if cover else None

    synced = list(
        PositionSnapshot.objects.filter(account=account, synced_at__isnull=False).values_list(
            "as_of", flat=True
        )
    )
    by_ticker: dict[str, list[dict]] = defaultdict(list)
    for event in events:
        if event["kind"] == "TRADE":
            by_ticker[event["ticker"]].append(event)

    verdict: dict[str, tuple[str, str, list[int]]] = {}  # referencia -> (estado, mensaje, ids a reemplazar)
    for ticker, trade_events in by_ticker.items():
        ins = _find_instrument(ticker)
        txs = list(confirmed.filter(instrument=ins)) if ins else []
        _mark_captured(trade_events, txs, existing, verdict)
        split_at = (
            StockSplit.objects.filter(
                account=account, instrument=ins, status=Transaction.Status.CONFIRMED
            ).aggregate(last=Max("effective_at"))["last"]
            if ins
            else None
        )
        _classify_ticker(trade_events, txs, existing, synced, cover_at, verdict, split_at)

    captured_cash = Counter(
        (e.kind, e.amount.normalize(), e.occurred_at.astimezone(NY).date(), e.instrument_id)
        for e in CashEvent.objects.filter(account=account, status=Transaction.Status.CONFIRMED).exclude(
            broker_reference__startswith="DW-"
        )
    )
    rows = []
    for event in events:
        if event["kind"] == "CASH":
            ins = _find_instrument(event["ticker"]) if event["ticker"] else None
            key = (
                event["cash_kind"],
                Decimal(event["amount"]).normalize(),
                _at(event).astimezone(NY).date(),
                ins.id if ins else None,
            )
            if event["reference"] in existing:
                status, message, replaces = "DUPLICATE", "Ya anexado al libro.", []
            elif captured_cash[key] > 0:
                captured_cash[key] -= 1
                status, message, replaces = "DUPLICATE", "Ya está en el libro (capturado a mano).", []
            else:
                status, message, replaces = "VALID", "", []
        else:
            status, message, replaces = verdict[event["reference"]]
        rows.append(
            {"event": event, "status": status, "errors": [message] if message else [], "replaces": replaces}
        )
    return rows


def _at(event: dict) -> datetime:
    return datetime.fromisoformat(event["executed_at"])


def _plain(value: Decimal) -> str:
    return format(value.normalize(), "f") if value != 0 else "0"


def _net(events: list[dict]) -> Decimal:
    return sum((_signed(e["operation"], Decimal(e["quantity"])) for e in events), ZERO)


def _mark_captured(events, txs, existing, verdict) -> None:
    """Lo que ya se capturó a mano o por CSV (sin referencia de PDF) no se anexa otra vez."""
    cents = Decimal("0.0001")
    captured = Counter(
        (
            t.operation,
            t.quantity.quantize(Q8),
            t.price_per_unit.quantize(cents),
            t.executed_at.astimezone(NY).date(),
        )
        for t in txs
        if t.origin in ("MANUAL", "IMPORT") and not t.broker_reference.startswith("DW-")
    )
    for event in events:
        if event["reference"] in existing:
            continue
        key = (
            event["operation"],
            Decimal(event["quantity"]).quantize(Q8),
            Decimal(event["price"]).quantize(cents),
            _at(event).astimezone(NY).date(),
        )
        if captured[key] > 0:
            captured[key] -= 1
            message = "Ya está en el libro (capturada a mano o por CSV)."
            verdict[event["reference"]] = ("DUPLICATE", message, [])


def _classify_ticker(events, txs, existing, synced, cover_at, verdict, split_at=None) -> None:
    """Dictamina las operaciones de una emisora simulando el libro que resultaría."""
    opening = max((t.executed_at for t in txs if t.origin == "OPENING"), default=None)
    estimated = [t for t in txs if t.origin == "SNAPSHOT"]
    for event in events:
        if event["reference"] in verdict:
            continue
        if event["reference"] in existing:
            verdict[event["reference"]] = ("DUPLICATE", "Ya anexada al libro.", [])
        elif opening and _at(event) <= opening:
            message = f"Ya incluida en el saldo de apertura del {opening.date()}: no se anexa."
            verdict[event["reference"]] = ("COVERED", message, [])
    pending = sorted(
        (e for e in events if e["reference"] not in verdict),
        key=lambda e: (e["executed_at"], e["operation"] != "BUY", e["reference"]),
    )
    if pending and not txs:
        # Emisora ajena al libro: lo anterior a la última cobertura solo entra si cierra en cero.
        before = [e for e in pending if cover_at and _at(e) <= cover_at]
        if before and not _closes_cleanly(before):
            message = "Historial incompleto de esta emisora en los PDF (no cierra en cero); no se anexa."
            for e in before:
                verdict[e["reference"]] = ("COVERED", message, [])
            pending = [e for e in pending if e not in before]
    if not pending:
        return

    replaced, reconciled = _match_periods(pending, estimated, synced, verdict)

    # Nada puede quedar antes de una venta que seguirá en el libro, ni vender más de lo que habrá.
    remaining = [t for t in txs if t.id not in replaced]
    last_sale = max((t.executed_at for t in remaining if t.operation == "SELL"), default=None)
    accepted: list[dict] = []
    for e in pending:
        ref = e["reference"]
        if ref in verdict:
            continue
        if split_at and _at(e) < split_at:
            message = (
                f"Hay un split posterior ({split_at.date()}); no se inserta una operación anterior a él."
            )
            verdict[ref] = ("DISCREPANCY", message, [])
            continue
        if last_sale and _at(e) < last_sale:
            message = (
                f"Hay ventas posteriores en el libro (última el {last_sale.date()}); no se inserta antes."
            )
            verdict[ref] = ("DISCREPANCY", message, [])
            continue
        if e["operation"] == "SELL":
            held = sum((_signed(t.operation, t.quantity) for t in remaining if t.executed_at <= _at(e)), ZERO)
            held += _net([x for x in accepted if _at(x) <= _at(e)])
            if Decimal(e["quantity"]) - held > REPLACE_TOLERANCE:
                message = (
                    f"Vende {e['quantity']} títulos y el libro solo tendría {_plain(held)}: faltan compras."
                )
                verdict[ref] = ("DISCREPANCY", message, [])
                continue
        accepted.append(e)

    # Un reemplazo es todo o nada: si algo no se puede anexar, no se revierte lo estimado.
    broken = any(verdict.get(ref, ("",))[0] == "DISCREPANCY" for ref in reconciled)
    ids = [] if broken else sorted(replaced)
    for e in accepted:
        ref = e["reference"]
        if ref not in reconciled:
            verdict[ref] = ("VALID", "", [])
        elif broken:
            verdict[ref] = ("DISCREPANCY", "Otra operación del mismo reemplazo no se puede anexar.", [])
        else:
            verdict[ref] = ("VALID", "Reemplaza lo estimado del reporte con el dato real.", ids)


def _match_periods(pending, estimated, synced, verdict) -> tuple[set[int], set[str]]:
    """Un periodo por sincronización: (la anterior, esta]. Devuelve los estimados a reemplazar y las
    referencias que los explican; lo que no concilia queda como discrepancia."""
    replaced: set[int] = set()
    reconciled: set[str] = set()
    if not estimated:
        return replaced, reconciled
    marks = sorted({t.executed_at for t in estimated} | set(synced))
    for start, end in reversed(list(zip([None, *marks[:-1]], marks, strict=True))):
        inside = [e for e in pending if (start is None or _at(e) > start) and _at(e) <= end]
        if not inside:
            continue
        est = [t for t in estimated if t.executed_at == end]
        net_pdf = _net(inside)
        net_est = sum((_signed(t.operation, t.quantity) for t in est), ZERO)
        if abs(net_pdf - net_est) <= REPLACE_TOLERANCE:
            replaced |= {t.id for t in est}
            reconciled |= {e["reference"] for e in inside}
            continue
        message = (
            f"No concilia con lo estimado del periodo que termina el {end.date()} (PDF {_plain(net_pdf)} "
            f"vs reporte {_plain(net_est)}). Queda pendiente: sube juntos todos los PDF "
            "de ese periodo, también los que ya cargaste."
        )
        for e in inside:
            verdict[e["reference"]] = ("DISCREPANCY", message, [])
    return replaced, reconciled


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
    key = combined[:20]  # identifica el conjunto de PDF aunque haya varios lotes
    same = ImportBatch.objects.filter(account=account, source=SOURCE, adapter_version=key)
    open_batch = same.filter(status=ImportBatch.Status.PREVIEW).first()
    if open_batch is not None:
        refresh_batch(open_batch)
        return open_batch, summary
    rows = classify_events(account, collect_events(docs))
    done = same.count()
    if done and not any(r["status"] in ("VALID", "DISCREPANCY") for r in rows):
        raise ImportError_("Este conjunto de PDF ya fue anexado a esta cuenta.")
    sha = combined if not done else hashlib.sha256(f"{combined}|{done}".encode()).hexdigest()
    names = ", ".join(d["name"] for d in docs)
    with db_transaction.atomic():
        batch = ImportBatch.objects.create(
            account=account, source=SOURCE, filename=names[:255], file_sha256=sha, adapter_version=key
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


@db_transaction.atomic
def refresh_batch(batch: ImportBatch) -> bool:
    """Vuelve a clasificar una vista previa contra el libro actual. True si algún estado cambió."""
    batch = ImportBatch.objects.select_for_update().get(pk=batch.pk)
    if batch.status != ImportBatch.Status.PREVIEW:
        return False
    rows = list(batch.rows.all())
    events = [{k: v for k, v in r.normalized.items() if k != "replaces"} for r in rows]
    fresh = {r["event"]["reference"]: r for r in classify_events(batch.account, events)}
    changed = False
    for row in rows:
        new = fresh[row.normalized["reference"]]
        if new["status"] != row.status or new["replaces"] != row.normalized.get("replaces", []):
            row.status, row.errors = new["status"], new["errors"]
            row.normalized = {**row.normalized, "replaces": new["replaces"]}
            row.save(update_fields=["status", "errors", "normalized"])
            changed = True
    return changed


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

    todo.sort(key=lambda r: (r.normalized["executed_at"], r.normalized["operation"] != "BUY", r.row_number))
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
    result["discrepancies"] = sum(1 for r in rows if r.status == S.DISCREPANCY)
    return result
