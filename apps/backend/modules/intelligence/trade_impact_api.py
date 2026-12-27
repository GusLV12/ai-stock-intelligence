from datetime import UTC, datetime, time, timedelta
from decimal import Decimal, InvalidOperation

from django.utils import timezone
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from modules.portfolio.sale_plan import public, sale_plan
from modules.pricing.services import latest_price
from modules.technical.api import _bars_for, _find_instrument
from modules.valuations.fair_value import plain

from .api import _policy_dict
from .holdings import BASE_CURRENCY, Holding, load_holdings
from .models import active_policy
from .risk_api import DEFAULT_WINDOW, _floats_to_decimal, _series_for
from .trade_impact import TradeImpactError, simulate

MAX_USD = Decimal("1e9")


def _positive(value, field):
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        raise serializers.ValidationError({field: "Número inválido."}) from None
    if not number.is_finite() or not Decimal("1e-8") <= number <= MAX_USD:
        raise serializers.ValidationError({field: "Debe ser un número positivo razonable."})
    return number


def _target(ticker: str, holdings: list) -> Holding:
    """La emisora con el precio que ya usa la cartera; si no la tienes, con su último precio o cierre guardado."""
    held = [h for h in holdings if h.asset_class != "CASH" and h.ticker.upper() == ticker]
    if len({h.instrument_id for h in held}) > 1:
        raise serializers.ValidationError({"ticker": "El símbolo corresponde a varias emisoras."})
    if held:
        if held[0].price is None:
            raise serializers.ValidationError({"ticker": f"{ticker} no tiene un precio guardado."})
        if held[0].currency != BASE_CURRENCY:
            raise serializers.ValidationError({"ticker": "Solo se simulan emisoras en USD."})
        return held[0]
    instrument = _find_instrument(ticker)
    if instrument is None:
        raise serializers.ValidationError(
            {"ticker": f"No conozco {ticker}. Búscala y ábrela en Técnico para descargar su historial."}
        )
    if instrument.currency != BASE_CURRENCY:
        raise serializers.ValidationError({"ticker": "Solo se simulan emisoras en USD."})
    options = []
    if quote := latest_price(instrument):
        options.append((quote.observed_at, quote.price, quote.provider))
    bars, provider = _bars_for(instrument.id, 1)
    if bars:
        # 21:00 UTC: hora aproximada del cierre en Nueva York.
        closed = datetime.combine(bars[-1]["date"], time(21), UTC)
        options.append((closed, Decimal(str(bars[-1]["close"])), provider))
    if not options:
        raise serializers.ValidationError(
            {"ticker": f"{ticker} no tiene un precio guardado. Ábrela en Técnico para descargarlo."}
        )
    observed, price, provider = max(options, key=lambda o: o[0])
    age = max(0.0, round((timezone.now() - observed).total_seconds() / 3600, 1))
    return Holding(
        ticker, instrument.name, instrument.id, instrument.asset_class, instrument.sector_kind, BASE_CURRENCY,
        "", "", Decimal(0), price, Decimal(0), Decimal(0), provider, age, instrument.quantity_scale,
    )  # fmt: skip


class TradeImpactView(APIView):
    """Antes y después de una compra o venta hipotética. No registra ni envía ninguna operación."""

    def post(self, request):
        data = request.data
        ticker = str(data.get("ticker") or "").strip().upper()
        if not ticker or len(ticker) > 20:
            raise serializers.ValidationError({"ticker": "Indica el símbolo de la emisora."})
        side, funding = data.get("side", "buy"), data.get("funding", "cash")
        if side not in ("buy", "sell"):
            raise serializers.ValidationError({"side": "Debe ser buy o sell."})
        if funding not in ("cash", "external"):
            raise serializers.ValidationError({"funding": "Debe ser cash o external."})
        amount, shares = data.get("amount"), data.get("shares")
        if (amount in (None, "")) == (shares in (None, "")):
            raise serializers.ValidationError({"amount": "Indica el monto o los títulos, solo uno."})

        loaded = load_holdings(request.user)
        holdings = loaded["holdings"]
        target = _target(ticker, holdings)
        usd = (
            _positive(amount, "amount")
            if shares in (None, "")
            else _positive(shares, "shares") * target.price
        )
        if usd > MAX_USD:
            raise serializers.ValidationError({"shares": "La operación es demasiado grande."})
        policy = active_policy(request.user)
        policy = _policy_dict(policy) if policy else None
        cash_missing = any(not c["available"] for c in loaded["provenance"]["cash_reports"])
        if policy and cash_missing:
            policy["min_cash_pct"] = None
        names = {h.instrument_id: h.ticker for h in [*holdings, target] if h.instrument_id}
        raw, _ = _series_for(list(names), timezone.localdate() - timedelta(days=DEFAULT_WINDOW))
        try:
            result = simulate(
                holdings, target, side, usd, funding, policy, {names[i]: bars for i, bars in raw.items()}
            )
        except TradeImpactError as exc:
            raise serializers.ValidationError({"detail": str(exc)}) from exc
        tax = None
        if side == "sell" and target.instrument_id:
            plan = sale_plan(request.user, {target.instrument_id: usd / target.price})
            tax = public(plan) if plan["rows"] else None
        warnings = [
            "El antes y el después no incluyen comisiones, impuestos ni el diferencial de compra y venta."
        ]
        if cash_missing:
            warnings.append("Falta el efectivo de alguna cuenta: los pesos pueden ser parciales.")
        if result["excluded"]:
            warnings.append(f"Fuera de los pesos, sin precio en USD: {', '.join(result['excluded'])}.")
        if result["after"]["volatility"] is None:
            warnings.append("Sin historial común suficiente: no se calcula la volatilidad.")
        elif result["after"]["history_coverage"] < 0.999:
            warnings.append("La volatilidad es parcial: no todas las emisoras tienen historial.")
        result.update(
            price_provider=target.price_provider, price_age_hours=target.price_age_hours, window_days=DEFAULT_WINDOW,
            tax=tax, has_policy=policy is not None, warnings=warnings, provenance=loaded["provenance"], fx=loaded["fx"],
            disclaimer="Simulación con precios observados. No registra ni envía operaciones y no es asesoría de inversión.",
        )  # fmt: skip
        return Response(plain(_floats_to_decimal(result)))
