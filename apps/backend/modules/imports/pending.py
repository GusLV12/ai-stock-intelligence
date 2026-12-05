"""Bajas observadas entre reportes y si el libro ya tiene ventas que las expliquen. No crea asientos.

Estados: registrada (ventas reales la cubren), estimada (la cubren, al menos en parte, ventas inferidas del
XLSX), parcial (solo cubren una parte), falta_registrar (un reporte posterior ya se aplicó y el libro cuadra sin
la venta, p. ej. por recompra o transferencia) y pendiente_revision (nada la explica todavía).
"""

from collections import Counter, defaultdict
from decimal import Decimal
from itertools import pairwise
from zoneinfo import ZoneInfo

from modules.portfolio.models import StockSplit, Transaction

from .models import PositionSnapshot
from .snapshots import QTY_TOLERANCE

MX = ZoneInfo("America/Mexico_City")
ZERO = Decimal(0)


def pending_sales(account):
    snapshots = list(
        PositionSnapshot.objects.filter(account=account).prefetch_related("lines").order_by("as_of", "id")
    )
    counts = Counter(s.as_of for s in snapshots)
    sales = _sales_by_ticker(account)
    synced = [s.as_of for s in snapshots if s.synced_at]
    pending = []
    for previous, current in pairwise(snapshots):  # en orden: la baja más antigua consume ventas primero
        # No adivinar el orden de dos archivos con la misma fecha.
        if counts[previous.as_of] != 1 or counts[current.as_of] != 1:
            continue
        before = {row.ticker: row.quantity for row in previous.lines.all()}
        after = {row.ticker: row.quantity for row in current.lines.all()}
        for ticker, old in sorted(before.items()):
            new = after.get(ticker, ZERO)
            difference = old - new
            if difference <= QTY_TOLERANCE:
                continue
            if (ticker, True) in _split_between(account, ticker, previous.as_of, current.as_of):
                continue  # un split inverso reduce títulos sin vender nada
            covered, estimated = _consume(sales.get(ticker, []), difference, previous.as_of, current.as_of)
            remaining = difference - covered
            if remaining <= QTY_TOLERANCE:
                status, remaining = "estimada" if estimated else "registrada", ZERO
            elif covered > 0:
                status = "parcial"
            elif any(when >= current.as_of for when in synced):
                status = "falta_registrar"
            else:
                status = "pendiente_revision"
            pending.append(
                {
                    "id": f"{previous.id}:{current.id}:{ticker}",
                    "ticker": ticker,
                    "quantity": str(difference),
                    "remaining": str(remaining),
                    "reported_before": str(old),
                    "reported_after": str(new),
                    "previous_snapshot": previous.id,
                    "current_snapshot": current.id,
                    "previous_as_of": previous.as_of,
                    "current_as_of": current.as_of,
                    "kind": "total" if new == 0 else "parcial",
                    "status": status,
                }
            )
    return pending


def _split_between(account, ticker, start, end) -> set:
    found = StockSplit.objects.filter(
        account=account,
        status=Transaction.Status.CONFIRMED,
        instrument__identifiers__kind="TICKER",
        instrument__identifiers__value__iexact=ticker,
        effective_at__gt=start,
        effective_at__lte=end,
        ratio__lt=1,
    )
    return {(ticker, True)} if found.exists() else set()


def _sales_by_ticker(account) -> dict[str, list[dict]]:
    sales = (
        Transaction.objects.filter(
            account=account,
            operation=Transaction.Operation.SELL,
            status=Transaction.Status.CONFIRMED,
            instrument__identifiers__kind="TICKER",
        )
        .values_list("instrument__identifiers__value", "executed_at", "quantity", "origin")
        .order_by("executed_at", "id")
    )
    out = defaultdict(list)
    for ticker, when, quantity, origin in sales:
        out[ticker.upper()].append({"at": when, "left": quantity, "estimated": origin == "SNAPSHOT"})
    return out


def _consume(sales: list[dict], needed: Decimal, start, end) -> tuple[Decimal, bool]:
    """Toma de las ventas disponibles lo que explica la baja; cada título vendido se usa una sola vez.

    Una venta real tiene fecha cierta: debe caer entre los dos reportes (días de México). Una estimada lleva la
    fecha del reporte con que se aplicó, que puede ser muy posterior a la baja."""
    covered, estimated = ZERO, False
    first, last = start.astimezone(MX).date(), end.astimezone(MX).date()
    for sale in sales:
        if covered >= needed:
            break
        if sale["left"] <= 0 or sale["at"] <= start:
            continue
        if not sale["estimated"] and not first <= sale["at"].astimezone(MX).date() <= last:
            continue
        take = min(sale["left"], needed - covered)
        sale["left"] -= take
        covered += take
        estimated = estimated or sale["estimated"]
    return covered, estimated
