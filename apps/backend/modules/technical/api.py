from collections import defaultdict
from decimal import Decimal, InvalidOperation
from itertools import groupby

from django.db.models import Count, Max, Q
from django.utils import timezone
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from modules.instruments.models import InstrumentIdentifier
from modules.intelligence.holdings import load_holdings
from modules.pricing.history_models import DailyClose
from modules.valuations.fair_value import plain

from . import indicators as ind
from . import trade_plan
from .models import TechnicalClose
from .signals import DEFAULTS, SignalError, analyze
from .split_view import split_factors

MAX_DAYS, DEFAULT_DAYS = 5000, 300
STALE_DAYS = 4  # un fin de semana largo ya es normal; más que eso se marca
DELAY_NOTE = "Cierres diarios de un proveedor gratuito: no son tiempo real y pueden tener retraso."


def _held_instrument_ids(user):
    """Las emisoras actuales de GBM vienen del reporte; otras cuentas usan el libro."""
    return {
        h.instrument_id
        for h in load_holdings(user)["holdings"]
        if h.instrument_id is not None and h.asset_class != "CASH"
    }


FRESH_GAP = 4  # días: un puente no convierte a un proveedor en atrasado
MIN_BARS = 30  # con menos velas, un proveedor más reciente no desplaza al que tiene historial


def _pick_provider(by_provider, preferred=()):
    """Un solo proveedor por gráfica (no se mezclan): primero que esté al día, después que sea de Técnico y
    al final el que tenga más velas."""
    enough = {p: days for p, days in by_provider.items() if len(days) >= MIN_BARS} or by_provider
    newest = max(days[-1] for days in enough.values())
    recent = [p for p, days in enough.items() if (newest - days[-1]).days <= FRESH_GAP]
    return max([p for p in recent if p in preferred] or recent, key=lambda p: len(enough[p]))


def _bar(r, factor=1.0):
    f = lambda v: None if v is None else float(v) * factor
    bar = {
        "date": r.date,
        "open": f(r.open),
        "high": f(r.high),
        "low": f(r.low),
        "close": float(r.close) * factor,
        "volume": r.volume,
    }
    if factor != 1.0:  # vela anterior a un split: se declara el factor aplicado
        bar["volume"] = None if r.volume is None else round(r.volume / factor)
        bar["split_factor"] = factor
    return bar


def _close_bar(r, factor=1.0):
    bar = {"date": r.date, "close": float(r.close) * factor}
    return bar if factor == 1.0 else {**bar, "split_factor": factor}


def _bars_of(rows, make=_bar):
    ordered = [rows[d] for d in sorted(rows)]
    factors = split_factors([(float(r.close), r.adj_close and float(r.adj_close)) for r in ordered])
    return [make(r, k) for r, k in zip(ordered, factors, strict=True)]


_CLOSE_FIELDS = ("instrument_id", "provider", "date", "close", "adj_close")
_BAR_FIELDS = ("instrument_id", "provider", "date", "open", "high", "low", "close", "volume", "adj_close")


def _bulk_bars_for(instrument_ids, days, prefer_technical=True, since=None, closes_only=False):
    """Une por proveedor las dos tablas sin modificarlas; el mismo día manda la vela de Técnico.

    Primero elige el proveedor con las fechas y después lee solo las velas que se van a usar: convertir todo el
    historial de cada emisora era casi todo el tiempo de la consulta. `since` y `closes_only` leen menos sin cambiar el
    proveedor elegido ni el ajuste por split, que se calcula de la vela más reciente hacia atrás."""
    ids = list(instrument_ids)
    dates = {ident: defaultdict(set) for ident in ids}
    technical = defaultdict(set)
    for model in (DailyClose, TechnicalClose):
        for ident, provider, day in model.objects.filter(instrument_id__in=ids).values_list(
            "instrument_id", "provider", "date"
        ):
            dates[ident][provider].add(day)
            if model is TechnicalClose:
                technical[ident].add(provider)

    chosen = {}  # emisora -> (proveedor, primer día que se muestra)
    for ident, by_provider in dates.items():
        if by_provider:
            ordered = {p: sorted(d) for p, d in by_provider.items()}
            provider = _pick_provider(ordered, technical[ident] if prefer_technical else ())
            first = ordered[provider][-days:][0]
            chosen[ident] = (provider, max(first, since) if since else first)

    fields, make = (_CLOSE_FIELDS, _close_bar) if closes_only else (_BAR_FIELDS, _bar)
    rows = {ident: {} for ident in chosen}
    if chosen:
        wanted = {
            "instrument_id__in": list(chosen),
            "provider__in": {p for p, _ in chosen.values()},
            "date__gte": min(first for _, first in chosen.values()),
        }
        for model in (DailyClose, TechnicalClose):  # Técnico al final: reemplaza la vela del mismo día
            for r in model.objects.filter(**wanted).values_list(*fields, named=True):
                provider, first = chosen[r.instrument_id]
                if r.provider == provider and r.date >= first:
                    rows[r.instrument_id][r.date] = r
    return {
        ident: (_bars_of(rows[ident], make), chosen[ident][0]) if ident in chosen else ([], None)
        for ident in ids
    }


def _bars_for(instrument_id, days):
    return _bulk_bars_for([instrument_id], days)[instrument_id]


def _freshness(bars, provider):
    last = bars[-1]["date"]
    age = (timezone.localdate() - last).days
    before_split = [b["date"] for b in bars if "split_factor" in b]
    return {
        "split_adjusted_until": before_split[-1] if before_split else None,
        "provider": provider,
        "last_bar": last,
        "age_days": age,
        "stale": age > STALE_DAYS,
        "note": DELAY_NOTE,
    }


# Periodo de cada vela agregada: semana ISO o mes calendario.
PERIODS = {"w": lambda d: tuple(d.isocalendar())[:2], "m": lambda d: (d.year, d.month)}


def _resample(bars, interval):
    """Agrupa cierres diarios en velas semanales o mensuales. `date` es la última sesión del periodo (la del
    periodo en curso aún puede cambiar) y `start` la primera. Si a algún día le falta un dato, la vela no lo
    inventa."""

    def whole(group, key, pick):
        values = [b[key] for b in group]
        return None if any(v is None for v in values) else pick(values)

    return [
        {
            "date": group[-1]["date"],
            "start": group[0]["date"],
            "open": group[0]["open"],
            "high": whole(group, "high", max),
            "low": whole(group, "low", min),
            "close": group[-1]["close"],
            "volume": whole(group, "volume", sum),
        }
        for group in (list(g) for _, g in groupby(bars, key=lambda b: PERIODS[interval](b["date"])))
    ]


def _line(dates, values, digits=4):
    return [
        {"time": d.isoformat(), "value": round(v, digits)}
        for d, v in zip(dates, values, strict=True)
        if v is not None
    ]


def _find_instrument(ticker, instrument_id=None):
    idents = InstrumentIdentifier.objects.filter(kind="TICKER", value__iexact=ticker).select_related(
        "instrument"
    )
    if instrument_id is not None:
        if not str(instrument_id).isdigit():
            raise serializers.ValidationError({"instrument_id": "Identificador inválido."})
        idents = idents.filter(instrument_id=instrument_id)
    ids = list(idents.order_by().values_list("instrument_id", flat=True).distinct()[:2])
    if len(ids) > 1:
        raise serializers.ValidationError(
            {"ticker": "El símbolo corresponde a varias emisoras; indica el instrumento."}
        )
    return idents.filter(instrument_id=ids[0]).first().instrument if ids else None


class SymbolsView(APIView):
    def get(self, request):
        held = _held_instrument_ids(request.user)

        def summaries(model):
            return {
                row["instrument_id"]: row
                for row in model.objects.values("instrument_id").annotate(
                    bars=Count("id"), last_bar=Max("date"), has_ohlc=Count("id", filter=Q(high__isnull=False))
                )
            }

        legacy, technical = summaries(DailyClose), summaries(TechnicalClose)
        out = []
        for ident in (
            InstrumentIdentifier.objects.filter(kind="TICKER").select_related("instrument").order_by("value")
        ):
            data = technical.get(ident.instrument_id) or legacy.get(ident.instrument_id) or {}
            out.append({"instrument_id": ident.instrument_id, "currency": ident.instrument.currency, "market": ident.instrument.market, "ticker": ident.value, "name": ident.instrument.name, "held": ident.instrument_id in held, "bars": data.get("bars", 0),
                        "last_bar": data.get("last_bar"), "has_ohlc": bool(data.get("has_ohlc"))})  # fmt: skip
        return Response(plain(out))


class AnalyzeView(APIView):
    """Velas, series de indicadores listas para graficar, señales con su regla y niveles de un ticker."""

    def get(self, request):
        ticker = str(request.query_params.get("ticker", "")).strip().upper()
        if not ticker:
            raise serializers.ValidationError({"ticker": "Indica un ticker."})
        try:
            days = int(request.query_params.get("days", DEFAULT_DAYS))
        except ValueError:
            raise serializers.ValidationError({"days": "Entero."}) from None
        if not 30 <= days <= MAX_DAYS:
            raise serializers.ValidationError({"days": f"Debe estar entre 30 y {MAX_DAYS}."})
        interval = request.query_params.get("interval", "d")
        if interval != "d" and interval not in PERIODS:
            raise serializers.ValidationError({"interval": "Usa d, w o m."})
        instrument = _find_instrument(ticker, request.query_params.get("instrument_id"))
        if instrument is None:
            raise serializers.ValidationError({"ticker": "Emisora no encontrada."})
        bars, provider = _bars_for(instrument.id, days)
        if len(bars) < 2:
            return Response({"ticker": ticker, "evaluable": False,
                             "note": "Sin historial guardado. Descárgalo en Técnico: «Actualizar acciones de mi cartera» o el buscador."})  # fmt: skip
        overrides = {k: v for k, v in request.query_params.items() if k in DEFAULTS}
        try:
            result = analyze(bars, overrides)
        except SignalError as exc:
            raise serializers.ValidationError({"detail": str(exc)}) from exc

        # Señales, niveles y contexto son siempre diarios; velas y series siguen el intervalo pedido.
        previous_close = bars[-2]["close"]
        freshness = _freshness(bars, provider)
        if interval != "d":
            bars = _resample(bars, interval)
        dates = [b["date"] for b in bars]
        closes = [b["close"] for b in bars]
        has_ohlc = all(b["high"] is not None for b in bars)
        p = result["params"]
        highs = [b["high"] for b in bars] if has_ohlc else None
        lows = [b["low"] for b in bars] if has_ohlc else None
        macd = ind.macd(closes)
        boll = ind.bollinger(closes)
        vols = [b["volume"] for b in bars]
        has_volume = all(v is not None for v in vols)
        channel = ind.donchian(highs, lows) if has_ohlc else {}
        stoch = ind.stochastic(highs, lows, closes) if has_ohlc else {}
        strength = ind.adx(highs, lows, closes) if has_ohlc else {}
        series = {
            "sma": _line(dates, ind.sma(closes, p["ma_days"])),
            "ema_fast": _line(dates, ind.ema(closes, p["ema_fast"])),
            "ema_slow": _line(dates, ind.ema(closes, p["ema_slow"])),
            "bollinger_upper": _line(dates, boll["upper"]),
            "bollinger_lower": _line(dates, boll["lower"]),
            "rsi": _line(dates, ind.rsi(closes, p["rsi_days"]), 2),
            "macd": _line(dates, macd["macd"]),
            "macd_signal": _line(dates, macd["signal"]),
            "macd_histogram": _line(dates, macd["histogram"]),
            "atr": _line(dates, ind.atr(highs, lows, closes, p["atr_days"])) if has_ohlc else [],
            "rvol": _line(dates, ind.relative_volume(vols, p["rvol_days"]), 2) if has_volume else [],
            "obv": _line(dates, ind.obv(closes, vols), 0) if has_volume else [],
            **{
                f"donchian_{k}": _line(dates, channel.get(k, []) or [None] * len(dates))
                for k in ("upper", "lower")
            },
            **{f"stoch_{k}": _line(dates, stoch.get(k) or [None] * len(dates), 2) for k in ("k", "d")},
            **{
                k: _line(dates, strength.get(k) or [None] * len(dates), 2)
                for k in ("adx", "plus_di", "minus_di")
            },
        }
        candles = [
            {
                "time": b["date"].isoformat(),
                "open": b["open"],
                "high": b["high"],
                "low": b["low"],
                "close": b["close"],
                "volume": b["volume"],
                **({"start": b["start"].isoformat()} if "start" in b else {}),
            }
            for b in bars
        ]
        return Response(plain({"ticker": ticker, "evaluable": True, "has_ohlc": has_ohlc, "freshness": freshness,
                               "interval": interval, "previous_close": previous_close, "candles": candles, "series": series, **result}))  # fmt: skip


class ScanView(APIView):
    """Señales disparadas hoy en las emisoras que tienes (solo las que tienen historial)."""

    def get(self, request):
        rows = []
        held = [
            h for h in load_holdings(request.user)["holdings"] if h.asset_class != "CASH" and h.instrument_id
        ]
        histories = _bulk_bars_for({h.instrument_id for h in held}, DEFAULT_DAYS)
        for h in held:
            bars, provider = histories[h.instrument_id]
            if len(bars) < 2:
                rows.append({"ticker": h.ticker, "evaluable": False, "note": "Sin historial."})
                continue
            res = analyze(bars)
            rows.append(
                {
                    "ticker": h.ticker, "evaluable": True, "freshness": _freshness(bars, provider),
                    "fired": [s["id"] for s in res["signals"] if s["fired"] is True],
                    "not_evaluable": [s["id"] for s in res["signals"] if s["fired"] is None],
                    "rsi": res["context"].get("rsi"), "last_close": res["context"]["last_close"],
                }
            )  # fmt: skip
        return Response(
            plain(
                {"rows": rows, "note": "Eventos reproducibles sobre cierres diarios; no son recomendaciones."}
            )
        )


def _dec(data, key, default=None, required=False):
    v = data.get(key)
    if v in (None, ""):
        if required:
            raise serializers.ValidationError({key: "Requerido."})
        return default
    try:
        d = Decimal(str(v))
    except InvalidOperation:
        raise serializers.ValidationError({key: "Número inválido."}) from None
    if not d.is_finite() or abs(d) > Decimal("1e12"):
        raise serializers.ValidationError({key: "Número inválido."})
    return d


class TradePlanView(APIView):
    def post(self, request):
        data = request.data if isinstance(request.data, dict) else {}
        raw_limits = data.get("limits") or {}
        if not isinstance(raw_limits, dict) or set(raw_limits) - set(trade_plan.DEFAULT_LIMITS):
            raise serializers.ValidationError(
                {"limits": f"Claves permitidas: {', '.join(trade_plan.DEFAULT_LIMITS)}."}
            )
        limits = {k: _dec(raw_limits, k) for k in raw_limits if raw_limits[k] not in (None, "")}
        try:
            scale = int(data.get("shares_scale", 0))
        except (TypeError, ValueError):
            raise serializers.ValidationError({"shares_scale": "Entero."}) from None
        try:
            result = trade_plan.evaluate(
                _dec(data, "entry", required=True), _dec(data, "stop", required=True), _dec(data, "target", required=True),
                _dec(data, "capital", required=True), _dec(data, "risk_budget"), str(data.get("side", "BUY")), scale,
                _dec(data, "slippage_pct", Decimal(0)), _dec(data, "commission_per_trade", Decimal(0)),
                _dec(data, "daily_loss_so_far", Decimal(0)), limits,
            )  # fmt: skip
        except trade_plan.PlanError as exc:
            raise serializers.ValidationError({"detail": str(exc)}) from exc
        return Response(plain({**result, "computed_at": timezone.now()}))
