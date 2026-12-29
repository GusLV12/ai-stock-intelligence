"""Antes de cerrar el año: lo ganado en las ventas del ejercicio y lo que resultaría de vender hoy lo que queda.

Las dos cifras usan el costo promedio actualizado de `average_cost.py`, para que se puedan sumar. No calcula el impuesto
ni dice qué conviene vender. Lo que el usuario marca «Aparte» en `tax_class.py`, y los fondos mientras no se marquen,
no suma con las acciones ni resta de ellas: no está confirmado que siga el art. 129 de la LISR.

Vender hoy es un supuesto: usa el último precio y el último tipo de cambio guardados, sin la comisión de la venta. El
INPC del mes en curso todavía no existe, así que lo comprado este mes no se actualiza.
"""

from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView

from modules.pricing.services import latest_fx

from .api import _stringify, fetch_banxico
from .average_cost import (
    ONE,
    _Data,
    _events,
    _month,
    _replay,
    average_cost_year,
    index_month_for_sale,
    update_factor,
)
from .fiscal import CENT, MX, ZERO
from .ledger_price import LedgerPrices
from .tax_class import SHARES, Rules


def _factor(bought, today, data, sale_index):
    if _month(bought) == _month(today):
        return ONE
    index = data.index(_month(bought))
    return None if index is None or sale_index is None else update_factor(index, sale_index)


def _open_row(instrument, quantity, layers, today, data, fx, rules, prices) -> dict:
    """Lo que resultaría de vender hoy toda la posición."""
    quote = prices.of(instrument)
    price = quote.observed
    rate = None if price is None else ONE if price.currency == "MXN" else fx and fx.rate
    sale_index = data.index(index_month_for_sale(today))
    parts = [(cost, _factor(bought, today, data, sale_index)) for cost, bought, _ in layers]
    reasons = []
    if quote.reason:
        reasons.append(quote.reason)
    elif not rate or (price.currency not in ("MXN", "USD")):
        reasons.append("falta el tipo de cambio de hoy")
    if any(cost is None for cost, _ in parts):
        reasons.append("falta el tipo de cambio de alguna compra")
    if any(factor is None for _, factor in parts):
        reasons.append("falta algún INPC")
    value = updated = None
    if not reasons:
        value = (quantity * quote.price * rate).quantize(CENT)
        updated = sum((cost * factor for cost, factor in parts), ZERO).quantize(CENT)
    return {
        "instrument": instrument.id,
        "quantity": quantity,
        "currency": None if price is None else price.currency,
        "ticker": next(
            (i.value for i in instrument.identifiers.all() if i.kind == "TICKER"), instrument.name
        ),
        "fund": rules.of(instrument.id, instrument.asset_class)["rule"] != SHARES,
        "value_mxn": value,
        "updated_cost_mxn": updated,
        "result_mxn": None if reasons else value - updated,
        "estimated": any(estimated for *_, estimated in layers),
        "price_at": price and price.observed_at,
        "reason": "; ".join(reasons) or None,
    }


def _total(rows):
    """La suma, o None si a alguna fila le falta su resultado: nunca un total parcial."""
    return None if any(r["result_mxn"] is None for r in rows) else sum((r["result_mxn"] for r in rows), ZERO)


def year_end(user, today=None) -> dict:
    today = today or timezone.now().astimezone(MX).date()
    sold = average_cost_year(user, today.year)
    data, fx, rows, rules = _Data(), latest_fx("USD", "MXN"), [], Rules(user)
    prices = LedgerPrices(user)
    for events in _events(user):
        _, quantity, layers = _replay(events, data)
        if quantity > 0:
            instrument = next(e.instrument for *_, e in events)
            rows.append(_open_row(instrument, quantity, layers, today, data, fx, rules, prices))
    rows.sort(key=lambda r: (r["result_mxn"] is None, r["result_mxn"] or ZERO, r["ticker"]))
    shares = [r for r in sold["rows"] if r["rule"] == SHARES]
    funds = [r for r in sold["rows"] if r["rule"] != SHARES]
    held = [r for r in rows if not r["fund"]]
    known = _total(held) is not None
    losing = [r for r in held if r["result_mxn"] is not None and r["result_mxn"] < 0]
    realized, losses = _total(shares), _total(losing) if known else None
    return {
        "year": today.year,
        "today": today,
        "rows": rows,
        "sold": {
            "shares": len(shares),
            "shares_mxn": realized,
            "funds": len(funds),
            "funds_mxn": _total(funds),
            "estimated": sum(1 for r in shares if r["estimated"]),
        },
        "losing": {
            "count": len(losing) if known else None,
            "losses_mxn": losses,
            "after_mxn": None if realized is None or losses is None else realized + losses,
            "estimated": [r["ticker"] for r in losing if r["estimated"]],
        },
        "fx": fx and {"rate": fx.rate, "provider": fx.provider, "observed_at": fx.observed_at},
        "price_at": min((r["price_at"] for r in rows if r["price_at"]), default=None),
        "missing_fix": sorted({*sold["missing_fix"], *data.missing_fix}),
        "missing_inpc": sorted({*sold["missing_inpc"], *data.missing_inpc}),
    }


def _public(found: dict) -> dict:
    flat = {key: _stringify([found[key]])[0] for key in ("sold", "losing", "fx") if found[key]}
    return found | flat | {"rows": _stringify(found["rows"])}


class YearEndView(APIView):
    """Siempre el año en curso. El POST trae de Banxico los datos que falten; solo se envían fechas."""

    def get(self, request):
        return Response(_public(year_end(request.user)))

    def post(self, request):
        found = year_end(request.user)
        reason = fetch_banxico(found["missing_fix"], found["missing_inpc"])
        return Response(_public(year_end(request.user)) | {"reason": reason})
