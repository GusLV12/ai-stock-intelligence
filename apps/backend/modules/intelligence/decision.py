"""Resumen para decidir (plan 12.3): lo que falta en la ficha para verla completa de un vistazo —valor estimado con el
precio de hoy, tendencia y peso en la cartera— y la conclusión que escribe el usuario. No califica ni recomienda."""

from decimal import Decimal

from django.db import transaction
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.exceptions import NotFound
from rest_framework.response import Response
from rest_framework.views import APIView

from modules.core.requests import as_id
from modules.instruments.known import UNGROUPED, industry_of
from modules.instruments.models import Instrument
from modules.technical import indicators as ind
from modules.technical.api import _bars_for, _freshness
from modules.technical.split_view import split_ratio
from modules.valuations.fair_value import plain
from modules.valuations.models import Valuation

from .api import policy_exposure
from .decision_models import DecisionNote
from .performance import _months_before
from .thesis_api import _price_day, _price_for, _text

ZERO = Decimal(0)
TREND_DAYS = 200
RSI_DAYS = 14
REVIEW_MONTHS = (1, 3, 6, 12)
MAX_NOTES = 20


def estimated_value(user, instrument, price) -> dict | None:
    """La última valuación guardada frente al precio de hoy. Un split posterior la lleva a la base de ese precio."""
    v = Valuation.objects.filter(user=user, instrument=instrument).first()
    if v is None:
        return None
    day = timezone.localdate(v.created_at)
    out = {
        "id": v.id,
        "date": day,
        "central": None,
        "low": None,
        "high": None,
        "margin": None,
        "upside": None,
    }
    central, span = v.output.get("central_value"), v.output.get("valuation_range") or {}
    if central is None or Decimal(central) <= 0:
        return out
    ratio = split_ratio(instrument.id, day, price[2] if price else timezone.localdate())
    out["central"] = Decimal(central) / ratio
    out.update({k: Decimal(span[k]) / ratio for k in ("low", "high") if span.get(k) is not None})
    if price and price[0] > 0 and price[1] == v.output.get("currency", price[1]):
        out["margin"] = (out["central"] - price[0]) / out["central"]
        out["upside"] = out["central"] / price[0] - 1
    return out


def trend(instrument) -> dict | None:
    """Último cierre frente a su media de 200 sesiones y RSI de 14. None si no hay cierres."""
    bars, provider = _bars_for(instrument.id, TREND_DAYS + 60)
    if len(bars) < 2:
        return None
    closes = [b["close"] for b in bars]
    average, rsi = ind.sma(closes, TREND_DAYS)[-1], ind.rsi(closes, RSI_DAYS)[-1]
    fresh = _freshness(bars, provider)
    return {
        "date": fresh["last_bar"],
        "stale": fresh["stale"],
        "provider": provider,
        "sessions": len(bars),
        "average": average,
        "from_average": None if not average else closes[-1] / average - 1,
        "rsi": rsi,
    }


def place(user, instrument, ticker: str) -> dict | None:
    """Peso de la emisora y de su sector, y los límites de la política que hoy pasan. None si no hay cartera valorada."""
    _, policy, result, _ = policy_exposure(user)
    if not result["evaluable"]:
        return None
    sector = industry_of(ticker, instrument.asset_class)
    mine = [
        p
        for p in result["positions"]
        if p["asset_class"] != "CASH"
        and (p["instrument_id"] == instrument.id if p["instrument_id"] else p["ticker"].upper() == ticker)
    ]
    grouped = sector != UNGROUPED
    about = {("position", p["ticker"]) for p in mine} | {("asset_class", instrument.asset_class)}
    if grouped:
        about.add(("industry", sector))
    return {
        "weight": sum((p["weight"] for p in mine), ZERO),
        "sector": sector if grouped else None,
        "sector_weight": result["by_industry"].get(sector, {}).get("weight", ZERO) if grouped else None,
        "has_policy": policy is not None,
        "limit": policy.max_position_pct if policy else None,
        "breaches": [
            {k: b[k] for k in ("type", "subject", "weight_pct", "limit_pct")}
            for b in result["breaches"]
            if (b["type"], b["subject"]) in about
        ],
        "excluded": ticker in {t.upper() for t in result["excluded"]},
    }


def _data(n: DecisionNote, price=None) -> dict:
    """`price`: el de hoy, para decir cuánto ha cambiado desde entonces."""
    change = None
    if price and n.price and n.price > 0:
        change = price[0] / (n.price / split_ratio(n.instrument_id, _price_day(n), price[2])) - 1
    return {"id": n.id, "conclusion": n.conclusion, "note": n.note, "review_on": n.review_on, "price": n.price,
            "currency": n.instrument.currency, "created_at": n.created_at, "change": change}  # fmt: skip


def decision(user, instrument, ticker: str, price) -> dict:
    notes = DecisionNote.objects.filter(user=user, instrument=instrument).select_related("instrument")
    return {
        "value": estimated_value(user, instrument, price),
        "trend": trend(instrument),
        "place": place(user, instrument, ticker),
        "notes": [_data(n, price) for n in notes[:MAX_NOTES]],
    }


def pending_reviews(user, today) -> list[DecisionNote]:
    """La última conclusión de cada emisora, si ya llegó la fecha que el usuario puso para volver a verla."""
    seen, due = set(), []
    for n in DecisionNote.objects.filter(user=user).select_related("instrument"):
        if n.instrument_id not in seen:
            seen.add(n.instrument_id)
            if n.review_on and n.review_on <= today:
                due.append(n)
    return sorted(due, key=lambda n: (n.review_on, n.id))


class DecisionsView(APIView):
    def post(self, request):
        data = request.data if isinstance(request.data, dict) else {}
        pk = as_id(data.get("instrument"), "instrument")
        instrument = Instrument.objects.filter(pk=pk, research_only=False).first() if pk else None
        if instrument is None:
            raise NotFound("Emisora no encontrada.")
        conclusion = data.get("conclusion")
        if conclusion not in DecisionNote.Conclusion.values:
            raise serializers.ValidationError(
                {"conclusion": "Elige observar, investigar, simular o descartar."}
            )
        months = data.get("review_months")
        if months not in (None, "") and str(months) not in {str(m) for m in REVIEW_MONTHS}:
            raise serializers.ValidationError({"review_months": "Elige 1, 3, 6 o 12 meses."})
        today = timezone.localdate()
        review_on = _months_before(today, -int(months)) if months not in (None, "") else None
        note = _text(data, "note", 1000)
        with transaction.atomic():
            last = DecisionNote.objects.filter(user=request.user, instrument=instrument).first()
            if (
                last
                and timezone.localdate(last.created_at) == today
                and (last.conclusion, last.note, last.review_on) == (conclusion, note, review_on)
            ):
                raise serializers.ValidationError({"detail": "Ya guardaste hoy esa misma conclusión."})
            price, source = _price_for(instrument)
            made = DecisionNote.objects.create(
                user=request.user, instrument=instrument, conclusion=conclusion, note=note, review_on=review_on,
                price=price, price_source=source,
            )  # fmt: skip
        return Response(plain(_data(made)), status=status.HTTP_201_CREATED)
