"""Varias emisoras en una sola gráfica: cuánto cambió cada una desde el mismo día (plan 7.1).

Todas parten de 0 % en el primer cierre que comparten y solo se usan los días en que todas tienen cierre, para que ninguna
gane por empezar antes o terminar después. Lee cierres guardados; no descarga nada. Es el pasado de cada precio, no el
rendimiento de tus compras ni una predicción."""

from datetime import date
from itertools import pairwise

from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from modules.portfolio.benchmark import FUNDS
from modules.technical.api import _find_instrument

from .performance import GAP, YEAR_DAYS, _fund, _months_before, _pct, _series, growth
from .risk import max_drawdown

MAX_TICKERS = 4
PERIODS = {"1m": 1, "6m": 6, "ytd": None, "1y": 12, "3y": 36, "5y": 60}
NO_DATA = "Faltan cierres guardados. Ábrela en Técnico para descargar su historial."


def align(series: dict, months: int | None) -> dict | None:
    """`series`: {emisora: {día: valor}}. Cambio en % de cada una desde el primer día común del periodo."""
    common = sorted(set.intersection(*(set(s) for s in series.values()))) if series else []
    if len(common) < 2:
        return None
    end = common[-1]
    wanted = date(end.year - 1, 12, 31) if months is None else _months_before(end, months)
    before = [d for d in common if d <= wanted]
    full = bool(before) and (wanted - before[-1]).days <= GAP
    start = before[-1] if full else next(d for d in common if d >= wanted)
    days = [d for d in common if d >= start]
    if len(days) < 2:
        return None
    span = (end - start).days
    rows = {}
    for name, values in series.items():
        base, last = values[start], values[end]
        rows[name] = {
            "points": [round((values[d] / base - 1) * 100, 2) for d in days],
            "change_pct": _pct(last / base - 1),
            # Por año solo si el periodo pasa de uno: anualizar unos meses exagera.
            "annual_pct": _pct((last / base) ** (YEAR_DAYS / span) - 1) if span > 370 else None,
            "drawdown_pct": _pct(max_drawdown([(d, values[d]) for d in days])),
        }
    return {
        "days": days,
        "full": full,
        # Quién recorta el periodo: la que empieza más tarde y la que termina antes.
        "starts_late": None if full else max(series, key=lambda n: min(series[n])),
        "ends_early": min(series, key=lambda n: max(series[n]))
        if len({max(s) for s in series.values()}) > 1
        else None,
        "holes": any((b - a).days > GAP for a, b in pairwise(days)),
        "rows": rows,
    }


def compare(tickers: list[str], period: str, dividends: bool, index: bool) -> dict:
    series, info, missing = {}, {}, []
    column = 2 if dividends else 1
    for ticker in tickers:
        instrument = _find_instrument(ticker)
        raw, provider = _series(instrument.id) if instrument else ([], None)
        if len(raw) < 2:
            reason = NO_DATA if instrument else "No la conozco. Búscala en Técnico y carga su historial."
            missing.append({"ticker": ticker, "reason": reason})
            continue
        series[ticker] = {row[0]: row[column] for row in growth(raw)}
        info[ticker] = {"provider": provider, "currency": instrument.currency, "index": False}
    if index and series and not set(series) & set(FUNDS):
        rows, fund = _fund(min(max(s) for s in series.values()))
        if fund:
            series[fund] = {row[0]: row[column] for row in rows}
            info[fund] = {"provider": None, "currency": "USD", "index": True}
        else:
            missing.append({"ticker": "S&P 500", "reason": "Faltan cierres de un fondo que lo siga."})
    found = align(series, PERIODS[period])
    if found is None:
        reason = "Estas emisoras no comparten días con cierre en el periodo." if len(series) > 1 else None
        return {"days": [], "rows": [], "missing": missing, "reason": reason}
    rows = [{"ticker": name, **info[name], **found["rows"][name]} for name in series]
    return found | {"rows": rows, "missing": missing, "reason": None}


class CompareView(APIView):
    def get(self, request):
        asked = [t.strip().upper() for t in request.query_params.get("tickers", "").split(",")]
        tickers = list(dict.fromkeys(t for t in asked if t))
        period = request.query_params.get("period", "1y")
        if not tickers or any(len(t) > 20 for t in tickers):
            raise serializers.ValidationError({"tickers": "Escribe el símbolo de al menos una emisora."})
        if len(tickers) > MAX_TICKERS:
            raise serializers.ValidationError({"tickers": f"Puedes comparar hasta {MAX_TICKERS} emisoras."})
        if period not in PERIODS:
            raise serializers.ValidationError({"period": "Ese periodo no existe."})
        flags = (request.query_params.get(name, "1") != "0" for name in ("dividends", "index"))
        return Response(compare(tickers, period, *flags))
