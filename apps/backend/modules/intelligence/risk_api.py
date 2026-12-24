from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

from django.utils import timezone
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from modules.instruments.models import InstrumentIdentifier
from modules.portfolio.benchmark import FUNDS
from modules.technical.api import _bulk_bars_for
from modules.valuations.fair_value import plain

from . import risk
from .holdings import load_holdings
from .models import active_policy

MIN_WINDOW, MAX_WINDOW, DEFAULT_WINDOW = 60, 1830, 365


def _series_for(instrument_ids, since):
    """Cierres desde `since`, uniendo las mismas tablas que la pantalla Técnico. Aquí, entre proveedores al día,
    gana el de historial más largo: la ventana no se acorta. Devuelve las series y los proveedores usados."""
    series, providers = {}, set()
    for ins_id, (bars, provider) in _bulk_bars_for(
        instrument_ids, MAX_WINDOW, prefer_technical=False, since=since, closes_only=True
    ).items():
        rows = [(bar["date"], bar["close"]) for bar in bars if bar["date"] >= since]
        if rows:
            series[ins_id] = rows
            providers.add(provider)
    return series, sorted(providers)


def _index_for(since):
    """Fondo que sigue al S&P 500 con más cierres guardados en la ventana, para medir la beta."""
    ids = dict(
        InstrumentIdentifier.objects.filter(kind="TICKER", value__in=FUNDS).values_list(
            "instrument_id", "value"
        )
    )
    series, _ = _series_for(list(ids), since) if ids else ({}, [])
    if not series:
        return None, None
    best = min(series, key=lambda pk: (-len(series[pk]), FUNDS.index(ids[pk])))
    return ids[best], series[best]


def risk_report(user, window: int, account_ids=None) -> dict:
    """Volatilidad, caída máxima y correlaciones históricas de las posiciones (opcionalmente solo de ciertas cuentas)."""
    if not MIN_WINDOW <= window <= MAX_WINDOW:
        raise ValueError(f"window_days debe estar entre {MIN_WINDOW} y {MAX_WINDOW}.")
    since = timezone.localdate() - timedelta(days=window)
    loaded = load_holdings(user, account_ids=account_ids)
    holdings = [h for h in loaded["holdings"] if h.value_base is not None]
    total = sum((h.value_base for h in holdings), Decimal(0))
    if total <= 0:
        return plain(
            {
                "evaluable": False,
                "note": "Sin posiciones valoradas: no hay riesgo que calcular.",
                "provenance": loaded["provenance"],
                "fx": loaded["fx"],
            }
        )
    by_instrument = {h.instrument_id: h for h in holdings if h.instrument_id}
    ticker_ids = defaultdict(set)
    for h in holdings:
        if h.instrument_id:
            ticker_ids[h.ticker].add(h.instrument_id)
    ambiguous = {ticker for ticker, ids in ticker_ids.items() if len(ids) > 1}
    by_instrument = {pk: h for pk, h in by_instrument.items() if h.ticker not in ambiguous}
    raw_series, providers = _series_for(list(by_instrument), since)
    series = {by_instrument[i].ticker: bars for i, bars in raw_series.items()}
    totals = defaultdict(Decimal)
    for h in holdings:
        totals[h.ticker] += h.value_base
    weights = {ticker: float(value / total) for ticker, value in totals.items()}
    index_ticker, index_bars = _index_for(since)
    result = risk.analyze(series, weights, index_bars)
    result["index"] = index_ticker
    if index_ticker is None and result["assets"]:
        result["warnings"].append(
            f"Sin beta: faltan cierres de {FUNDS[0]}. Búscalo y ábrelo en Técnico para descargar su historial."
        )
    losses = (result.get("portfolio") or {}).get("daily_losses")
    if losses:  # en dinero, sobre el valor actual; las posiciones y el efectivo ya están en USD
        losses["var_95_usd"] = Decimal(repr(losses["var_95"])) * total
        losses["expected_shortfall_95_usd"] = Decimal(repr(losses["expected_shortfall_95"])) * total
    portfolio = result.get("portfolio") or {}
    if fall := portfolio.get("worst_fall"):
        fall["value_usd"] = Decimal(repr(fall["value"])) * total
        policy = active_policy(user) if account_ids is None else None  # el límite es de la cartera completa
        if policy and policy.max_drawdown_pct is not None:
            fall["limit_pct"] = policy.max_drawdown_pct
            fall["over_limit"] = Decimal(repr(-fall["value"])) * 100 > policy.max_drawdown_pct
    if ambiguous:
        result["warnings"].append(
            "Símbolos ambiguos excluidos del riesgo: " + ", ".join(sorted(ambiguous)) + "."
        )
    no_history = sorted(h.ticker for h in holdings if h.asset_class != "CASH" and h.ticker not in series)
    if no_history:
        result["warnings"].append(
            "Sin historial guardado: "
            + ", ".join(no_history)
            + ". Descárgalo en Técnico con «Actualizar acciones de mi cartera»."
        )
    result.update(
        evaluable=bool(result["assets"]), requested_window_days=window,
        provenance=loaded["provenance"], fx=loaded["fx"],
        providers=providers,
        disclaimer="Métricas históricas, no predicen el riesgo futuro ni son asesoría de inversión.",
    )  # fmt: skip
    return plain(_floats_to_decimal(result))


class RiskView(APIView):
    """Volatilidad, caída máxima y correlaciones históricas con ventana explícita (`window_days`)."""

    def get(self, request):
        raw = request.query_params.get("window_days", DEFAULT_WINDOW)
        try:
            window = int(raw)
        except (TypeError, ValueError):
            raise serializers.ValidationError({"window_days": "Entero de días."}) from None
        try:
            return Response(risk_report(request.user, window))
        except ValueError:
            raise serializers.ValidationError(
                {"window_days": f"Debe estar entre {MIN_WINDOW} y {MAX_WINDOW}."}
            ) from None


def _floats_to_decimal(obj):
    """plain() serializa Decimal; las métricas en float se pasan a Decimal(str()) para tener texto estable."""
    if isinstance(obj, float):
        return Decimal(repr(round(obj, 10)))
    if isinstance(obj, dict):
        return {k: _floats_to_decimal(v) for k, v in obj.items()}
    if isinstance(obj, list | tuple):
        return [_floats_to_decimal(v) for v in obj]
    return obj
