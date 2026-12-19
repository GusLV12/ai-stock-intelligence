"""Bajas y alzas observadas entre reportes y si el libro ya tiene ventas o compras que las expliquen. No crea
asientos.

Estados: registrada (operaciones reales la cubren), estimada (la cubren, al menos en parte, operaciones
inferidas del XLSX), parcial (solo cubren una parte), falta_registrar (un reporte posterior ya se aplicó y el
libro cuadra sin la operación, p. ej. por recompra o transferencia) y pendiente_revision (nada la explica
todavía).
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
    return _pending(account, Transaction.Operation.SELL)


def pending_buys(account):
    return _pending(account, Transaction.Operation.BUY)


def _pending(account, operation):
    selling = operation == Transaction.Operation.SELL
    snapshots = list(
        PositionSnapshot.objects.filter(account=account).prefetch_related("lines").order_by("as_of", "id")
    )
    counts = Counter(s.as_of for s in snapshots)
    trades = _trades_by_ticker(account, operation)
    synced = [s.as_of for s in snapshots if s.synced_at]
    pending = []
    for previous, current in pairwise(
        snapshots
    ):  # en orden: el cambio más antiguo consume operaciones primero
        # No adivinar el orden de dos archivos con la misma fecha.
        if counts[previous.as_of] != 1 or counts[current.as_of] != 1:
            continue
        before = {row.ticker: row.quantity for row in previous.lines.all()}
        after = {row.ticker: row.quantity for row in current.lines.all()}
        for ticker in sorted(before if selling else after):
            old, new = before.get(ticker, ZERO), after.get(ticker, ZERO)
            difference = old - new if selling else new - old
            if difference <= QTY_TOLERANCE:
                continue
            if _split_between(account, ticker, previous.as_of, current.as_of, reverse=selling):
                continue  # un split cambia la cantidad de títulos sin comprar ni vender
            covered, estimated = _consume(trades.get(ticker, []), difference, previous.as_of, current.as_of)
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
                    "id": f"{previous.id}:{current.id}:{ticker}" + ("" if selling else ":compra"),
                    "side": operation,
                    "ticker": ticker,
                    "quantity": str(difference),
                    "remaining": str(remaining),
                    "reported_before": str(old),
                    "reported_after": str(new),
                    "previous_snapshot": previous.id,
                    "current_snapshot": current.id,
                    "previous_as_of": previous.as_of,
                    "current_as_of": current.as_of,
                    "kind": ("total" if new == 0 else "parcial")
                    if selling
                    else ("nueva" if old == 0 else "aumento"),
                    "status": status,
                }
            )
    return pending


def _split_between(account, ticker, start, end, reverse: bool) -> bool:
    """Split inverso (menos títulos) si `reverse`; directo (más títulos) si no."""
    return StockSplit.objects.filter(
        account=account,
        status=Transaction.Status.CONFIRMED,
        instrument__identifiers__kind="TICKER",
        instrument__identifiers__value__iexact=ticker,
        effective_at__gt=start,
        effective_at__lte=end,
        **({"ratio__lt": 1} if reverse else {"ratio__gt": 1}),
    ).exists()


def _trades_by_ticker(account, operation) -> dict[str, list[dict]]:
    trades = (
        Transaction.objects.filter(
            account=account,
            operation=operation,
            status=Transaction.Status.CONFIRMED,
            instrument__identifiers__kind="TICKER",
        )
        .values_list("instrument__identifiers__value", "executed_at", "quantity", "origin")
        .order_by("executed_at", "id")
    )
    out = defaultdict(list)
    for ticker, when, quantity, origin in trades:
        # Una apertura también sale de un reporte: no prueba la compra.
        out[ticker.upper()].append(
            {"at": when, "left": quantity, "estimated": origin in ("SNAPSHOT", "OPENING")}
        )
    return out


def _consume(trades: list[dict], needed: Decimal, start, end) -> tuple[Decimal, bool]:
    """Toma de las operaciones disponibles lo que explica el cambio; cada título se usa una sola vez.

    Una operación real tiene fecha cierta: debe caer entre los dos reportes (días de México). Una estimada lleva la
    fecha del reporte con que se aplicó, que puede ser muy posterior al cambio."""
    covered, estimated = ZERO, False
    first, last = start.astimezone(MX).date(), end.astimezone(MX).date()
    for sale in trades:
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
