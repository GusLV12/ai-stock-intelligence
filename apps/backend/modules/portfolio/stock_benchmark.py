"""Cada compra, repetida en un fondo del S&P 500: qué habría ganado ese dinero durante el mismo tiempo.

Va por lotes FIFO, los mismos de la ganancia por acción: el costo de cada compra entra al fondo ese día y sale el día en
que se vendió esa parte, o sigue dentro si no se ha vendido. Por eso la suma de las emisoras es la del total. El fondo
se mide con su cierre ajustado, que reinvierte sus dividendos antes de impuestos. Solo usa cierres guardados.
"""

from collections import defaultdict
from decimal import Decimal

from django.utils import timezone

from .benchmark import FUNDS, fund_prices
from .history import _day
from .models import LotDisposal, TaxLot, Transaction

ZERO = Decimal(0)
GAP = 7  # días que puede tener un cierre del fondo para representar a una fecha


def index_gains(user, today=None) -> dict:
    """{gains: {emisora: ganancia del fondo o None}, ticker, as_of, reason}. Solo compras en dólares."""
    confirmed, parts, unknown = Transaction.Status.CONFIRMED, [], set()
    sold = defaultdict(list)
    for d in LotDisposal.objects.filter(sale__account__owner=user, sale__status=confirmed).select_related(
        "sale"
    ):
        sold[d.lot_id].append((_day(d.sale.executed_at), d.cost_basis))
    lots = TaxLot.objects.filter(account__owner=user, transaction__status=confirmed, currency="USD")
    today = today or _day(timezone.now())
    for lot in lots.select_related("transaction"):
        # Un saldo de apertura no dice cuándo se compró: sin esa fecha no hay comparación.
        if lot.transaction.origin == Transaction.Origin.OPENING:
            unknown.add(lot.instrument_id)
            continue
        bought, left = _day(lot.acquired_at), lot.total_cost
        for day, cost in sold[lot.id]:
            parts.append((lot.instrument_id, bought, day, cost))
            left -= cost
        if lot.quantity_remaining > 0:
            parts.append((lot.instrument_id, bought, today, left))
    empty = {"gains": {}, "ticker": None, "as_of": None, "reason": None}
    if not parts:
        return empty
    days = sorted({day for _, start, end, _ in parts for day in (start, end)})
    ticker, prices, as_of = fund_prices(days, GAP)
    if prices is None:
        reason = f"faltan cierres de {FUNDS[0]} desde tu primera compra; ábrelo en Técnico para descargarlos"
        return empty | {"reason": reason}
    price, gains = dict(zip(days, prices, strict=True)), defaultdict(lambda: ZERO)
    for instrument, start, end, cost in parts:
        gains[instrument] += cost * (price[end] / price[start] - 1)
    return {
        "gains": dict(gains) | dict.fromkeys(unknown),
        "ticker": ticker,
        "as_of": as_of,
        "reason": None,
    }
