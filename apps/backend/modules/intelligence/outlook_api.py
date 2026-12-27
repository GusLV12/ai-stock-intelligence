"""Rango posible de la cartera: lo que tienes hoy con altibajos como los de su historial. Solo lee."""

from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

from django.utils import timezone
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from modules.calculators.engine import CalcError
from modules.calculators.service import dec
from modules.valuations.fair_value import plain

from . import outlook
from .holdings import load_holdings
from .models import active_policy
from .risk_api import MAX_WINDOW, _floats_to_decimal, _series_for

MONTHS = (3, 6, 12, 24)
YEARS = {
    1: 400,
    3: 1100,
    5: MAX_WINDOW,
}  # días de calendario; 1 año lleva margen para juntar 252 sesiones comunes
DEFAULT_LIMIT = Decimal(20)
NOTE = (
    "Es un escenario, no una predicción ni una probabilidad real: supone que los altibajos futuros se parecerán a los del "
    "historial. Una crisis que no esté en él no aparece, y puedes perder más que el peor caso."
)


def history(user, years: int = 5) -> dict:
    """Serie diaria de la cartera de hoy, su valor en USD y lo que falte. `reason` dice por qué no hay serie."""
    loaded = load_holdings(user)
    out = {"loaded": loaded, "total": Decimal(0), "providers": [], "logs": [], "reason": None}
    if loaded["unpriced"]:
        out["reason"] = f"Falta el precio de {', '.join(sorted(set(loaded['unpriced'])))}."
        return out
    holdings = loaded["holdings"]
    if any(h.value_base is None for h in holdings):
        out["reason"] = "Falta el tipo de cambio del dólar."
        return out
    out["total"] = total = sum((h.value_base for h in holdings), Decimal(0))
    if total <= 0:
        out["reason"] = "No tienes posiciones con valor."
        return out
    weights = defaultdict(float)  # por emisora, no por símbolo: dos pueden compartirlo
    names = {}
    for h in holdings:
        key = "CASH" if h.asset_class == "CASH" else h.instrument_id or f"?{h.ticker}"
        weights[key] += float(h.value_base / total)
        names[key] = h.ticker
    ids = [key for key in weights if isinstance(key, int)]
    series, out["providers"] = _series_for(ids, timezone.localdate() - timedelta(days=YEARS[years]))
    series = {pk: [(day, float(close)) for day, close in rows] for pk, rows in series.items()}
    found = outlook.portfolio_logs(
        {str(k): v for k, v in series.items()}, {str(k): w for k, w in weights.items()}
    )
    names = {str(k): name for k, name in names.items()}
    found["without_history"] = sorted(names[k] for k in found["without_history"])
    found["starts_late"] = names.get(found["starts_late"])
    return out | found


def outlook_report(user, months: int, annual_pct: Decimal, years: int) -> dict:
    past = history(user, years)
    loaded, total, logs = past["loaded"], past["total"], past["logs"]
    out = {
        "evaluable": past["reason"] is None, "reason": past["reason"], "months": months, "annual_pct": annual_pct,
        "years": years, "value_usd": total, "note": NOTE, "provenance": loaded["provenance"], "fx": loaded["fx"],
    }  # fmt: skip
    if past["reason"]:
        return plain(out)
    policy = active_policy(user)
    own_limit = policy.max_drawdown_pct if policy else None
    limit = own_limit if own_limit is not None else DEFAULT_LIMIT
    annual = float(annual_pct / 100)
    run = outlook.simulate(logs, months, annual, float(limit / 100))
    names = ("p10", "p25", "p50", "p75", "p90")

    def money(change):
        return total * (1 + Decimal(repr(change)))

    out.update(
        path=[
            {"month": i, **{name: money(v) for name, v in zip(names, row, strict=True)}}
            for i, row in enumerate([[0.0] * 5, *run.pop("path")])
        ],
        worst_5_usd=money(run["worst_5"]),
        best_5_usd=money(run["best_5"]),
        **run,
        fall_limit_pct=limit,
        fall_limit_is_policy=own_limit is not None,
        history={k: past[k] for k in ("from", "to", "covered", "without_history", "starts_late", "providers")}
        | {"days": len(logs)},
        backtests=[outlook.backtest(logs, m, annual) for m in outlook.TESTED],
    )
    return plain(_floats_to_decimal(out))


def _option(raw, name, allowed, default):
    if raw in (None, ""):
        return default
    if raw not in {str(v) for v in allowed}:
        raise serializers.ValidationError({name: f"Usa {', '.join(map(str, allowed))}."})
    return int(raw)


class OutlookView(APIView):
    def get(self, request):
        q = request.query_params
        months = _option(q.get("months"), "months", MONTHS, 12)
        years = _option(q.get("years"), "years", YEARS, 5)
        try:
            annual = dec(q.get("annual_pct") or "0", "Rendimiento anual")
        except CalcError as exc:
            raise serializers.ValidationError({"annual_pct": str(exc)}) from exc
        if not -50 <= annual <= 50:
            raise serializers.ValidationError({"annual_pct": "Rendimiento anual: debe estar entre -50 y 50."})
        return Response(outlook_report(request.user, months, annual, years))
