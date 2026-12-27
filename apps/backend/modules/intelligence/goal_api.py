"""Meta de inversión del usuario: una sola, que se guarda, se reemplaza o se quita. No mueve dinero ni registra nada."""

import re
from datetime import date
from decimal import Decimal

from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView

from modules.calculators.engine import CalcError
from modules.calculators.service import dec
from modules.portfolio.pesos import MX
from modules.valuations.fair_value import plain

from . import goal
from .goal_models import InvestmentGoal
from .holdings import load_holdings
from .outlook import goal_swings
from .outlook_api import history
from .risk_api import _floats_to_decimal

CENT = Decimal("0.01")
MAX_AMOUNT = Decimal(10) ** 12
RATES = {"low": "low_pct", "mid": "mid_pct", "high": "high_pct"}
NOTE = (
    "Son escenarios con un rendimiento supuesto y constante, no una predicción. El mercado sube y baja, y puedes perder "
    "dinero. No incluyen impuestos ni comisiones."
)


def _today() -> date:
    return timezone.now().astimezone(MX).date()


def _number(data, field, label, low, high) -> Decimal:
    if data.get(field) in (None, ""):
        raise serializers.ValidationError({field: f"{label}: escribe un número."})
    try:
        value = dec(data[field], label)
    except CalcError as exc:
        raise serializers.ValidationError({field: str(exc)}) from exc
    if not low <= value <= high:
        raise serializers.ValidationError({field: f"{label}: debe estar entre {low:,f} y {high:,f}."})
    return value.quantize(CENT)


def _month(raw, today: date) -> date:
    text = str(raw or "")
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", text, re.ASCII) or text[:4] == "0000":
        raise serializers.ValidationError({"target_month": "Elige el mes y el año de tu meta."})
    month = date(int(text[:4]), int(text[5:]), 1)
    if not 1 <= goal.months_between(today, month) <= goal.MAX_MONTHS:
        raise serializers.ValidationError(
            {"target_month": "La fecha debe estar entre el próximo mes y dentro de 50 años."}
        )
    return month


def _clean(data, today: date) -> dict:
    currency = data.get("currency")
    if currency not in InvestmentGoal.Currency.values:
        raise serializers.ValidationError({"currency": "Elige pesos o dólares."})
    out = {
        "amount": _number(data, "amount", "Meta", CENT, MAX_AMOUNT),
        "currency": currency,
        "target_month": _month(data.get("target_month"), today),
        "monthly": _number(data, "monthly", "Aportación mensual", Decimal(0), MAX_AMOUNT),
        "low_pct": _number(data, "low_pct", "Rendimiento bajo", Decimal(-50), Decimal(50)),
        "mid_pct": _number(data, "mid_pct", "Rendimiento medio", Decimal(-50), Decimal(50)),
        "high_pct": _number(data, "high_pct", "Rendimiento alto", Decimal(-50), Decimal(50)),
        "inflation_pct": None
        if data.get("inflation_pct") in (None, "")
        else _number(data, "inflation_pct", "Inflación", Decimal(0), Decimal(50)),
    }
    if not out["low_pct"] <= out["mid_pct"] <= out["high_pct"]:
        raise serializers.ValidationError(
            {"mid_pct": "Ordena los rendimientos: el bajo no puede pasar del medio, ni el medio del alto."}
        )
    return out


def starting_point(user, currency: str) -> dict:
    """Lo que hay hoy, en la moneda de la meta. Si falta un precio o el tipo de cambio no hay cifra: no se inventa."""
    loaded = load_holdings(user)
    fx, out = loaded["fx"], {"value": None, "reason": None, "warnings": [], "fx": None}
    if loaded["unpriced"]:
        out["reason"] = f"Falta el precio de {', '.join(sorted(set(loaded['unpriced'])))}."
    elif any(h.value_base is None for h in loaded["holdings"]) or (currency == "MXN" and not fx):
        out["reason"] = "Falta el tipo de cambio del dólar."
    if out["reason"]:
        return out
    total = sum((h.value_base for h in loaded["holdings"]), Decimal(0))
    if currency == "MXN" or any(h.currency == "MXN" for h in loaded["holdings"]):
        out["fx"] = fx
    out["value"] = total * fx["rate"] if currency == "MXN" else total
    if any(not c["available"] or c.get("conflict") for c in loaded["provenance"]["cash_reports"]):
        out["warnings"].append("No incluye el efectivo de alguna cuenta, porque no está en un reporte.")
    ages = [h.price_age_hours for h in loaded["holdings"] if h.price_age_hours is not None]
    out["price_age_hours"] = max(ages, default=None)
    return out


def swings(user, saved, projection) -> dict:
    """Los mismos supuestos con altibajos como los del historial de la cartera de hoy."""
    past = history(user)
    if past["reason"]:
        return {"scenarios": None, "reason": past["reason"]}
    rates = {k: float(getattr(saved, f) / 100) for k, f in RATES.items()}
    out = goal_swings(
        past["logs"],
        float(projection["start"]),
        float(saved.monthly),
        float(saved.amount),
        projection["months"],
        rates,
    )
    return _floats_to_decimal(out) | {"reason": None, "from": past["from"], "to": past["to"]}


def describe(user) -> dict:
    today = _today()
    saved = InvestmentGoal.objects.filter(user=user).first()
    if saved is None:
        return {"goal": None, "projection": None, "today": today, "note": NOTE}
    out = {
        "goal": {
            "amount": saved.amount, "currency": saved.currency, "target_month": saved.target_month,
            "monthly": saved.monthly, "low_pct": saved.low_pct, "mid_pct": saved.mid_pct, "high_pct": saved.high_pct,
            "inflation_pct": saved.inflation_pct, "updated_at": saved.updated_at,
        },
        "start": starting_point(user, saved.currency),
        "projection": None,
        "reason": None,
        "today": today,
        "note": NOTE,
    }  # fmt: skip
    if out["start"]["value"] is None:
        out["reason"] = f"No se puede calcular desde lo que tienes hoy. {out['start']['reason']}"
    elif goal.months_between(today, saved.target_month) < 1:
        out["reason"] = "La fecha de tu meta ya llegó. Elige una nueva para ver los escenarios."
    else:
        out["projection"] = goal.project(
            start=out["start"]["value"], target=saved.amount, monthly=saved.monthly, today=today,
            target_month=saved.target_month, rates={k: getattr(saved, f) for k, f in RATES.items()},
            inflation=saved.inflation_pct,
        )  # fmt: skip
        out["swings"] = swings(user, saved, out["projection"])
    return out


class GoalView(APIView):
    def get(self, request):
        return Response(plain(describe(request.user)))

    def put(self, request):
        data = request.data if isinstance(request.data, dict) else {}
        InvestmentGoal.objects.update_or_create(user=request.user, defaults=_clean(data, _today()))
        return Response(plain(describe(request.user)))

    def delete(self, request):
        InvestmentGoal.objects.filter(user=request.user).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
