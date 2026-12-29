"""Cada compra, repetida en un fondo del S&P 500: qué habría ganado ese dinero durante el mismo tiempo.

Va por lotes FIFO, los mismos de la ganancia por acción: el costo de cada compra entra al fondo ese día y sale el día en
que se vendió esa parte, o sigue dentro si no se ha vendido. Por eso la suma de las emisoras es la del total. El fondo
se mide con su cierre ajustado, que reinvierte sus dividendos antes de impuestos. Solo usa cierres guardados.

El último cierre del fondo suele ser de ayer y el precio de tus acciones, de hoy. Para no apuntar a tu favor o en tu
contra lo que se movió el mercado hoy, tus acciones se comparan con su cierre de ese mismo día (`same_day_change`).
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


def same_day_change(user, prices, instruments: dict, as_of) -> tuple[dict, set]:
    """({emisora: lo que hay que sumar a su ganancia de hoy para tenerla al cierre de `as_of`}, las que no tienen
    cierre de ese día y siguen con su último precio). `prices`: LedgerPrices.

    Lo comprado después de ese día aún no ha ganado nada, igual que en el fondo; lo vendido después cuenta a ese cierre."""
    change, without = defaultdict(lambda: ZERO), set()
    if as_of is None:
        return change, without
    confirmed = Transaction.Status.CONFIRMED
    lots = TaxLot.objects.filter(account__owner=user, transaction__status=confirmed, currency="USD")
    for lot in lots.filter(quantity_remaining__gt=0):
        instrument, units = instruments[lot.instrument_id], lot.quantity_remaining
        quote = prices.of(instrument, lot.account_id)
        if quote.price is None:
            continue  # sin precio no hay ganancia que ajustar
        if _day(lot.acquired_at) > as_of:
            change[instrument.id] += lot.total_cost * units / lot.quantity_acquired - units * quote.price
        elif (close := prices.on(instrument, lot.account_id, as_of)) is not None:
            change[instrument.id] += units * (close - quote.price)
        elif _day(quote.observed.observed_at) != as_of:
            without.add(instrument.id)
    late = LotDisposal.objects.filter(
        sale__account__owner=user,
        sale__status=confirmed,
        sale__currency="USD",
        sale__executed_at__date__gte=as_of,
    )
    for d in late.select_related("sale", "lot"):
        if _day(d.sale.executed_at) <= as_of:
            continue
        if _day(d.lot.acquired_at) > as_of:
            change[d.lot.instrument_id] += d.cost_basis - d.net_proceeds
        elif (close := prices.on(instruments[d.lot.instrument_id], d.lot.account_id, as_of)) is not None:
            change[d.lot.instrument_id] += d.quantity * close - d.net_proceeds
        else:
            without.add(d.lot.instrument_id)
    return change, without
