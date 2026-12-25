"""Operaciones leídas de los PDF que todavía no están en el libro. Solo se leen: aquí no se escribe nada.

Quedan pendientes, por ejemplo, las compras de un mes que un movimiento estimado posterior junta con las del siguiente:
no se anexan hasta tener los dos estados, para no contarlas dos veces.
"""

from collections import defaultdict
from datetime import date
from decimal import Decimal
from zoneinfo import ZoneInfo

from modules.portfolio.models import Transaction

from .drivewealth_ledger import REPLACE_TOLERANCE, SOURCE, _at, _existing_references, _mark_captured, _signed
from .models import ImportRow
from .snapshots import _find_instrument

MX = ZoneInfo("America/Mexico_City")
ZERO = Decimal(0)


def pending_trades(account) -> list[dict]:
    """Cada operación una sola vez, aunque se haya leído en varios PDF."""
    existing, found = _existing_references(account), {}
    waiting = (ImportRow.Status.DISCREPANCY, ImportRow.Status.VALID)
    for row in ImportRow.objects.filter(
        batch__account=account, batch__source=SOURCE, status__in=waiting
    ).order_by("id"):
        n = row.normalized or {}
        if n.get("kind") == "TRADE" and n["reference"] not in existing:
            found.setdefault(n["reference"], n)
    return list(found.values())


def _never_short(trades: list[Transaction]) -> bool:
    held = ZERO
    for t in sorted(trades, key=lambda t: (t.executed_at, t.operation == "SELL")):
        held += _signed(t.operation, t.quantity)
        if held < -REPLACE_TOLERANCE:
            return False
    return True


def missing_until(account, currency: str, txs: list[Transaction], until: date) -> tuple[list, list[dict]]:
    """Lo que le falta al libro (`txs`, sus operaciones confirmadas) hasta ese día: (se puede contar, no se puede).

    Se cuenta lo que espera a que se sustituya un estimado posterior de la misma emisora: ese estimado prueba que la
    operación falta en el libro y todavía no pesa en el periodo. Lo demás no se supone: se devuelve para avisarlo.
    Las operaciones que se cuentan son objetos sin guardar, con `id` negativo."""
    by_ticker = defaultdict(list)
    for event in pending_trades(account):
        if event.get("currency", "USD") == currency and _at(event).astimezone(MX).date() <= until:
            by_ticker[event["ticker"]].append(event)
    counted, left = [], []
    for ticker, events in sorted(by_ticker.items()):
        ins = _find_instrument(ticker)
        own = [t for t in txs if ins and t.instrument_id == ins.id]
        captured: dict = {}
        _mark_captured(events, own, set(), captured)
        opening = max((t.executed_at for t in own if t.origin == "OPENING"), default=None)
        events = [e for e in events if e["reference"] not in captured and not (opening and _at(e) <= opening)]
        if not events:
            continue
        new = [
            Transaction(
                id=-(len(counted) + i), account=account, instrument=ins, operation=e["operation"],
                quantity=Decimal(e["quantity"]), price_per_unit=Decimal(e["price"]), fees=Decimal(e["fees"]),
                currency=currency, executed_at=_at(e), origin=Transaction.Origin.IMPORT,
            )
            for i, e in enumerate(events, start=1)
        ]  # fmt: skip
        last = max(t.executed_at for t in new)
        awaited = any(t.origin == Transaction.Origin.SNAPSHOT and t.executed_at > last for t in own)
        real = [t for t in own if t.origin != Transaction.Origin.SNAPSHOT]
        if awaited and _never_short(real + new):
            counted += new
        else:
            left += events
    return counted, left
