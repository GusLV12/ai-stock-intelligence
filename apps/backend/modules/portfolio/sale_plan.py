"""Qué pasaría con el resultado fiscal del año si vendieras hoy ciertos títulos. No guarda nada ni dice qué vender.

Parte de `year_end.py`: con costo promedio, vender una parte lleva la misma parte del costo actualizado. A la venta se le
resta la comisión que el broker ha cobrado en el año más reciente del libro. El 10 % es la tasa del art. 129 de la LISR,
solo como referencia: si le aplica a cada venta lo confirma un contador, y no se descuentan pérdidas de otros años.
"""

from decimal import Decimal, InvalidOperation

from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from .api import _stringify
from .broker_costs import fee_rates
from .fiscal import CENT, ZERO
from .year_end import year_end

RATE = Decimal("0.10")
MAX_SALES = 100


def _reference_tax(result) -> Decimal:
    return max(result, ZERO) * RATE


def sale_plan(user, sales: dict[int, Decimal], today=None) -> dict:
    """`sales`: {id de emisora: títulos}. Pedir más de los que hay en el libro vende los que hay y lo dice."""
    found, rates = year_end(user, today), fee_rates(user)
    held, rows = {r["instrument"]: r for r in found["rows"]}, []
    for instrument, wanted in sales.items():
        r = held.get(instrument)
        if r is None:
            continue
        quantity = min(wanted, r["quantity"])
        part = quantity / r["quantity"]
        fee_rate = rates.get(r["currency"], (None, ZERO))[1]
        row = {
            "ticker": r["ticker"], "fund": r["fund"], "estimated": r["estimated"], "reason": r["reason"],
            "quantity": quantity, "left": r["quantity"] - quantity, "capped": wanted > r["quantity"],
            "value_mxn": None, "fee_mxn": None, "result_mxn": None,
        }  # fmt: skip
        if not r["reason"]:
            value = (r["value_mxn"] * part).quantize(CENT)
            fee = (value * fee_rate).quantize(CENT)
            cost = (r["updated_cost_mxn"] * part).quantize(CENT)
            row |= {"value_mxn": value, "fee_mxn": fee, "result_mxn": value - fee - cost}
        rows.append(row)
    known = all(r["result_mxn"] is not None for r in rows)

    def add(key, picked):
        return sum((r[key] for r in picked), ZERO) if known else None

    before = found["sold"]["shares_mxn"]
    shares = add("result_mxn", [r for r in rows if not r["fund"]])
    after = None if before is None or shares is None else before + shares
    return {
        "year": found["year"],
        "rows": rows,
        "missing": [i for i in sales if i not in held],
        "value_mxn": add("value_mxn", rows),
        "fee_mxn": add("fee_mxn", rows),
        "shares_mxn": shares,
        "apart_mxn": add("result_mxn", [r for r in rows if r["fund"]]),
        "before_mxn": before,
        "after_mxn": after,
        # Negativo: menos impuesto. Solo cuenta lo que baja de una ganancia; una pérdida sobrante no devuelve nada hoy.
        "tax_change_mxn": None
        if after is None
        else (_reference_tax(after) - _reference_tax(before)).quantize(CENT),
        "price_at": found["price_at"],
        "fx": found["fx"],
    }


def public(plan: dict) -> dict:
    return _stringify([plan])[0] | {
        "rows": _stringify(plan["rows"]),
        "fx": plan["fx"] and _stringify([plan["fx"]])[0],
    }


def _sales(raw) -> dict[int, Decimal]:
    error = serializers.ValidationError({"sales": "Indica cuántos títulos venderías de cada emisora."})
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_SALES:
        raise error
    out = {}
    for item in raw:
        if not isinstance(item, dict) or type(item.get("instrument")) is not int:
            raise error
        try:
            quantity = Decimal(str(item.get("quantity")))
        except InvalidOperation:
            raise error from None
        if not quantity.is_finite() or not Decimal("1e-8") <= quantity <= Decimal("1e12"):
            raise error
        if item["instrument"] in out:
            raise serializers.ValidationError({"sales": "Cada emisora va una sola vez."})
        out[item["instrument"]] = quantity
    return out


class SalePlanView(APIView):
    def post(self, request):
        sales = _sales(request.data.get("sales") if isinstance(request.data, dict) else None)
        plan = sale_plan(request.user, sales)
        if plan["missing"]:
            raise serializers.ValidationError({"sales": "Alguna de esas emisoras no está en tu libro."})
        return Response(public(plan))
