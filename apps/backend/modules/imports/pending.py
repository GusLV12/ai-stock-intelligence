"""Bajas y alzas observadas entre reportes y si el libro ya tiene ventas o compras que las expliquen. No crea
asientos.

Estados: registrada (operaciones reales la cubren), estimada (la cubren, al menos en parte, operaciones
inferidas del XLSX), parcial (solo cubren una parte), falta_registrar (un reporte posterior ya se aplicó y el
libro cuadra sin la operación, p. ej. por recompra o transferencia) y pendiente_revision (nada la explica
todavía). Lo que el usuario enlaza a mano cuenta como operación real y no se usa para otro cambio.
"""

from collections import Counter, defaultdict
from decimal import Decimal
from itertools import pairwise
from zoneinfo import ZoneInfo

from modules.portfolio.models import StockSplit, Transaction

from .models import DifferenceLink, PositionSnapshot
from .services import ImportError_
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
    unexplained = []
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
            linked = [t for t in trades.get(ticker, []) if t["link"] == (previous.id, current.id)]
            by_hand = min(sum((t["quantity"] for t in linked), ZERO), difference)
            covered, estimated = _consume(
                trades.get(ticker, []), difference - by_hand, previous.as_of, current.as_of
            )
            covered += by_hand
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
                    "links": [_trade_data(t) for t in linked],
                    "candidates": [],
                }
            )
            if remaining:
                unexplained.append(pending[-1])
    # Al final, cuando ya se sabe qué operaciones reales no explican ningún otro cambio.
    for item in unexplained:
        item["candidates"] = [
            _trade_data(t)
            for t in trades.get(item["ticker"], [])
            if not t["estimated"] and t["link"] is None and t["left"] == t["quantity"]
        ]
    return pending


def link_difference(account, difference_id: str, transaction_id: int) -> DifferenceLink:
    """Solo se enlaza lo que la propia lista ofrece: operación real, misma emisora y mismo sentido, sin usar."""
    item = next((p for p in pending_sales(account) + pending_buys(account) if p["id"] == difference_id), None)
    if item is None:
        raise ImportError_("Ese cambio entre reportes ya no existe. Actualiza la página.")
    if transaction_id not in {c["transaction"] for c in item["candidates"]}:
        raise ImportError_("Esa operación no puede explicar este cambio o ya explica otro.")
    link, created = DifferenceLink.objects.get_or_create(
        transaction_id=transaction_id,
        defaults={
            "previous_snapshot_id": item["previous_snapshot"],
            "current_snapshot_id": item["current_snapshot"],
            "ticker": item["ticker"],
        },
    )
    if not created:
        raise ImportError_("Esa operación ya explica otro cambio.")
    return link


def _trade_data(trade: dict) -> dict:
    return {
        "transaction": trade["id"],
        "executed_at": trade["at"],
        "quantity": str(trade["quantity"]),
        "price": str(trade["price"]),
    }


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
        .values_list(
            "instrument__identifiers__value",
            "executed_at",
            "quantity",
            "origin",
            "id",
            "price_per_unit",
            "difference_link__previous_snapshot",
            "difference_link__current_snapshot",
        )
        .order_by("executed_at", "id")
    )
    out = defaultdict(list)
    for ticker, when, quantity, origin, pk, price, previous, current in trades:
        # Una apertura también sale de un reporte: no prueba la compra.
        out[ticker.upper()].append(
            {
                "id": pk,
                "at": when,
                "quantity": quantity,
                "left": quantity,
                "price": price,
                "estimated": origin in ("SNAPSHOT", "OPENING"),
                "link": (previous, current) if previous else None,
            }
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
        if sale["link"] or sale["left"] <= 0 or sale["at"] <= start:
            continue
        if not sale["estimated"] and not first <= sale["at"].astimezone(MX).date() <= last:
            continue
        take = min(sale["left"], needed - covered)
        sale["left"] -= take
        covered += take
        estimated = estimated or sale["estimated"]
    return covered, estimated
