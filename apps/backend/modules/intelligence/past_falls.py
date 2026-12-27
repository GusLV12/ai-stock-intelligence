"""Qué le pasaría a la cartera de hoy si se repitiera una caída real del S&P 500, o si el índice cayera cierto porcentaje.

Las caídas salen de los cierres guardados del fondo que sigue al índice: del máximo al punto más bajo antes de
recuperarlo. A cada posición se le aplica lo que hizo su precio entre esas dos fechas. A la que no cotizaba, o no tiene
cierres de entonces, se le supone lo que cayó el índice por su beta, y se marca como estimada. El efectivo no cambia.

Es un escenario, no una predicción: la próxima caída puede ser distinta y pegarle a otras empresas. Solo lee.
"""

from bisect import bisect_right
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView

from modules.valuations.fair_value import plain

from .holdings import load_holdings
from .risk import beta, returns
from .risk_api import MAX_WINDOW, _floats_to_decimal, _index_for, _series_for

MIN_FALL = 0.08
MAX_FALLS = 5
GAP = timedelta(days=7)
DROPS = (-0.10, -0.20, -0.30)
ZERO = Decimal(0)


def find_falls(bars: list) -> list[dict]:
    """Caídas de al menos 8 % desde un máximo; las más hondas, de la más reciente a la más antigua."""
    if not bars:
        return []
    (peak_day, peak), low, found = bars[0], None, []

    def close(recovered):
        if low and low[1] / peak - 1 <= -MIN_FALL:
            found.append({"from": peak_day, "to": low[0], "index": low[1] / peak - 1, "recovered": recovered})

    for day, price in bars[1:]:
        if price >= peak:
            close(day)
            peak_day, peak, low = day, price, None
        elif low is None or price < low[1]:
            low = (day, price)
    close(None)
    deepest = sorted(found, key=lambda f: f["index"])[:MAX_FALLS]
    return sorted(deepest, key=lambda f: f["from"], reverse=True)


def change_between(bars: list, start, end) -> float | None:
    """Cambio entre los últimos cierres hasta cada fecha; None si alguno falta o queda a más de una semana."""
    days, picked = [d for d, _ in bars], []
    for day in (start, end):
        i = bisect_right(days, day)
        if not i or day - days[i - 1] > GAP:
            return None
        picked.append(bars[i - 1][1])
    return picked[1] / picked[0] - 1 if picked[0] > 0 else None


def _impact(values: dict, changes: dict) -> dict:
    """`values`: {clave: USD}. `changes`: {clave: (cambio, estimado)}."""
    total = sum(values.values(), ZERO)
    rows = [
        {"key": k, "change": change, "estimated": estimated, "change_usd": values[k] * Decimal(repr(change))}
        for k, (change, estimated) in changes.items()
    ]
    lost = sum((r["change_usd"] for r in rows), ZERO)
    guessed = sum((values[r["key"]] for r in rows if r["estimated"]), ZERO)
    rows.sort(key=lambda r: r["change_usd"])
    return {
        "portfolio": float(lost / total),
        "change_usd": lost,
        "estimated_weight": float(guessed / total),
        "positions": rows,
    }


def past_falls(user) -> dict:
    loaded = load_holdings(user)
    values, names, excluded = defaultdict(Decimal), {}, set(loaded["unpriced"])
    for h in loaded["holdings"]:
        if h.value_base is None:
            excluded.add(h.ticker)
            continue
        key = "CASH" if h.asset_class == "CASH" else h.instrument_id or f"?{h.ticker}"
        values[key] += h.value_base
        names[key] = h.ticker
    total = sum(values.values(), ZERO)
    out = {
        "evaluable": False, "reason": None, "value_usd": total, "excluded": sorted(excluded), "index": None,
        "falls": [], "drops": [], "provenance": loaded["provenance"], "fx": loaded["fx"],
    }  # fmt: skip
    if total <= 0:
        return out | {"reason": "No tienes posiciones con valor."}
    since = timezone.localdate() - timedelta(days=MAX_WINDOW)
    ticker, index = _index_for(since)
    if not index:
        return out | {"reason": "Faltan los cierres de VOO. Búscalo y ábrelo en Técnico para descargarlos."}
    index = [(day, float(price)) for day, price in index]
    ids = [k for k in values if isinstance(k, int)]
    series, providers = _series_for(ids, since)
    series = {k: [(day, float(price)) for day, price in rows] for k, rows in series.items()}
    market = dict(returns(index))
    betas = {k: beta(dict(returns(rows)), market) for k, rows in series.items()}
    held = [k for k in values if k != "CASH"]

    def by_beta(key, move):
        """Lo que caería por su beta (1 si no se puede medir); nadie pierde más de lo que vale."""
        measured = betas.get(key)
        return max(-1.0, move * (1.0 if measured is None else measured))

    def named(result):
        for r in result["positions"]:
            r["ticker"] = names[r.pop("key")]
        return result

    falls = []
    for fall in find_falls(index):
        changes = {}
        for key in held:
            real = change_between(series.get(key, []), fall["from"], fall["to"])
            changes[key] = (by_beta(key, fall["index"]), True) if real is None else (real, False)
        falls.append(fall | named(_impact(values, changes)))
    drops = [
        {"index": move} | named(_impact(values, {k: (by_beta(k, move), betas.get(k) is None) for k in held}))
        for move in DROPS
    ]
    return out | {
        "evaluable": True, "index": ticker, "from": index[0][0], "to": index[-1][0], "providers": providers,
        "falls": falls, "drops": drops,
    }  # fmt: skip


class PastFallsView(APIView):
    def get(self, request):
        return Response(plain(_floats_to_decimal(past_falls(request.user))))
