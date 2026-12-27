"""Costo promedio actualizado por INPC: REFERENCIA para el contador, aparte del libro y de su costo FIFO.

Reproduce la mecánica del art. 129 de la LISR; no calcula el impuesto ni decide si una venta entra en ese artículo.

* Por emisora y sumando todas las cuentas del usuario: el costo promedio es del contribuyente, no de cada cuenta.
* Costo = importe pagado más comisiones de compra, en pesos. Cada venta retira la misma proporción de cada compra.
* Actualización (art. 17-A del CFF): INPC del mes anterior a la venta entre INPC del mes de la compra, hasta el
  diezmilésimo y nunca menor que 1.
* Tipo de cambio (art. 20 del CFF): el publicado en el DOF el día anterior a la operación, es decir, el FIX que
  Banxico determinó el día hábil previo a esa publicación.

Si falta un dato no hay cifra: nunca se sustituye por otra."""

from datetime import date, timedelta
from decimal import ROUND_DOWN, Decimal

from modules.pricing.models import FxRate, PriceIndex

from .fiscal import CENT, MX, ZERO, _no_fix_day
from .models import StockSplit, Transaction
from .tax_class import Rules

METHOD = "art129-promedio-v1"
ONE = Decimal(1)
FACTOR = Decimal("0.0001")
ESTIMATED = ("SNAPSHOT", "OPENING")


def _business_before(day: date) -> date:
    day -= timedelta(days=1)
    while _no_fix_day(day):
        day -= timedelta(days=1)
    return day


def fix_day_for(day: date) -> date:
    """Día en que se determinó el FIX publicado en el DOF el último día hábil anterior a la operación."""
    return _business_before(_business_before(day))


def _month(day: date) -> date:
    return day.replace(day=1)


def index_month_for_sale(day: date) -> date:
    return _month(_month(day) - timedelta(days=1))


def update_factor(bought: Decimal, sold: Decimal) -> Decimal:
    return max(ONE, (sold / bought).quantize(FACTOR, rounding=ROUND_DOWN))


class _Data:
    def __init__(self):
        rows = FxRate.objects.filter(base="USD", quote="MXN", provider="BANXICO_FIX")
        self.fix = {r.observed_at.astimezone(MX).date(): r.rate for r in rows}
        self.inpc = dict(PriceIndex.objects.values_list("month", "value"))
        self.missing_fix, self.missing_inpc = set(), set()

    def rate(self, currency, day):
        if currency == "MXN":
            return ONE
        if currency != "USD":
            return None
        wanted = fix_day_for(day)
        if wanted not in self.fix:
            self.missing_fix.add(wanted)
        return self.fix.get(wanted)

    def index(self, month):
        if month not in self.inpc:
            self.missing_inpc.add(month)
        return self.inpc.get(month)


def _events(user):
    """Movimientos vigentes por emisora, en orden. A la misma hora: split, compra y venta."""
    by_instrument = {}
    splits = StockSplit.objects.filter(account__owner=user, status=Transaction.Status.CONFIRMED)
    for s in splits:
        by_instrument.setdefault(s.instrument_id, []).append((s.effective_at, 0, s.id, s))
    txs = (
        Transaction.objects.filter(account__owner=user, status=Transaction.Status.CONFIRMED)
        .select_related("instrument", "account")
        .prefetch_related("instrument__identifiers")
    )
    for t in txs:
        order = 1 if t.operation == Transaction.Operation.BUY else 2
        by_instrument.setdefault(t.instrument_id, []).append((t.executed_at, order, t.id, t))
    return [sorted(rows, key=lambda r: r[:3]) for rows in by_instrument.values()]


def _sale_row(tx, held, layers, data):
    """Resultado de una venta. `layers` son las compras vivas: [costo en pesos, fecha, estimada]."""
    day = tx.executed_at.astimezone(MX).date()
    share = tx.quantity / held if held > 0 else None
    sold_rate = data.rate(tx.currency, day)
    sale_index = data.index(index_month_for_sale(day))
    parts = [(cost, data.index(_month(bought))) for cost, bought, _ in layers]
    reasons = []
    if share is None or share > 1:
        reasons.append("la venta supera los títulos comprados")
    if sold_rate is None or any(cost is None for cost, _ in parts):
        reasons.append("falta algún tipo de cambio")
    if sale_index is None or any(index is None for _, index in parts):
        reasons.append("falta algún INPC")
    row = {
        "id": tx.id,
        "account_id": tx.account_id,
        "account": tx.account.name,
        "ticker": next((i.value for i in tx.instrument.identifiers.all() if i.kind == "TICKER"), ""),
        "instrument": tx.instrument.name,
        "instrument_id": tx.instrument_id,
        "asset_class": tx.instrument.asset_class,
        "executed_at": tx.executed_at,
        "quantity": tx.quantity,
        "estimated": tx.origin in ESTIMATED or any(est for *_, est in layers),
        "reason": "; ".join(reasons) or None,
        "proceeds_mxn": None,
        "cost_mxn": None,
        "updated_cost_mxn": None,
        "result_mxn": None,
    }
    if not reasons:
        proceeds = ((tx.quantity * tx.price_per_unit - tx.fees) * sold_rate).quantize(CENT)
        cost = (sum((c for c, _ in parts), ZERO) * share).quantize(CENT)
        updated = (sum((c * update_factor(index, sale_index) for c, index in parts), ZERO) * share).quantize(
            CENT
        )
        row |= {"proceeds_mxn": proceeds, "cost_mxn": cost, "updated_cost_mxn": updated, "result_mxn": proceeds - updated}  # fmt: skip
    return row


def _replay(events, data, year=None):
    """Recorre los movimientos de una emisora: (ventas de ese año, títulos que quedan, compras vivas)."""
    rows, held, layers = [], {}, []
    for at, order, _, e in events:
        total = sum(held.values(), ZERO)
        if order == 0:
            held[e.account_id] = held.get(e.account_id, ZERO) * e.ratio
        elif order == 1:
            day = at.astimezone(MX).date()
            rate = data.rate(e.currency, day)
            cost = None if rate is None else (e.quantity * e.price_per_unit + e.fees) * rate
            layers.append([cost, day, e.origin in ESTIMATED])
            held[e.account_id] = held.get(e.account_id, ZERO) + e.quantity
        else:
            if at.astimezone(MX).year == year:
                rows.append(_sale_row(e, total, layers, data))
            left = total - e.quantity
            held[e.account_id] = held.get(e.account_id, ZERO) - e.quantity
            if left <= 0:
                layers = []  # posición cerrada: la siguiente compra empieza un promedio nuevo
            else:
                for layer in layers:
                    layer[0] = None if layer[0] is None else layer[0] * left / total
    return rows, sum(held.values(), ZERO), layers


def average_cost_year(user, year: int, account_id=None) -> dict:
    """Ventas del ejercicio con costo promedio actualizado. El filtro de cuenta elige qué ventas se muestran, pero el
    promedio siempre incluye las compras de todas las cuentas."""
    data = _Data()
    rows = []
    for events in _events(user):
        last_sale = max(
            (
                i
                for i, (at, order, _, _) in enumerate(events)
                if order == 2 and at.astimezone(MX).year == year
            ),
            default=None,
        )
        if last_sale is None:
            continue
        rows += _replay(events[: last_sale + 1], data, year)[0]
    rules = Rules(user)
    for row in rows:
        row |= rules.of(row["instrument_id"], row["asset_class"])
    if account_id is not None:
        rows = [r for r in rows if r["account_id"] == account_id]
    rows.sort(key=lambda r: (r["executed_at"], r["id"]))
    incomplete = [r for r in rows if r["reason"]]

    def total_of(key, group=rows):
        return None if incomplete else sum((r[key] for r in group), ZERO)

    return {
        "year": year,
        "method": METHOD,
        "rows": rows,
        "totals": {
            **{k: total_of(k) for k in ("proceeds_mxn", "cost_mxn", "updated_cost_mxn", "result_mxn")},
            "result_estimated": total_of("result_mxn", [r for r in rows if r["estimated"]]),
            "estimated_sales": sum(1 for r in rows if r["estimated"]),
            "incomplete_sales": len(incomplete),
        },
        "missing_fix": sorted(data.missing_fix),
        "missing_inpc": sorted(data.missing_inpc),
        "note": (
            "Referencia para tu contador: costo promedio por emisora de todas tus cuentas, actualizado con el INPC, y "
            "tipo de cambio publicado el día anterior. No determina el impuesto ni si cada venta, en especial la de "
            "fondos, entra en el art. 129 de la LISR."
        ),
    }
