"""Emisoras que sigues sin tenerlas: su último cierre, el cambio de la sesión, su año y qué ha hecho desde que la sigues.

Solo lee cierres guardados; se descargan con los de tu cartera (`technical/portfolio_refresh.py`). La lista se escribe
desde aquí por símbolo o con la estrella del buscador de Técnico."""

from collections import defaultdict
from decimal import Decimal

from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView

from modules.portfolio.day_change import MAX_GAP
from modules.technical.alerts import current_threshold
from modules.technical.api import _bulk_bars_for, _find_instrument
from modules.technical.models import PriceAlert, WatchlistEntry
from modules.technical.portfolio_refresh import follow

from .holdings import load_holdings
from .price_range import GAP, NY, PLACES, YEAR, shown, year_range

MAX_ENTRIES = 100


def _pct(now: Decimal, before: Decimal) -> Decimal:
    return (now / before - 1) * 100


def moves(closes: list, followed_on) -> dict:
    """Cambio de la última sesión y desde el cierre vigente el día en que se empezó a seguir."""
    day, last = closes[-1]
    out = {"day_pct": None, "since_pct": None}
    if len(closes) > 1 and (day - closes[-2][0]).days <= MAX_GAP and closes[-2][1] > 0:
        out["day_pct"] = _pct(last, closes[-2][1])
    before = [c for c in closes if c[0] <= followed_on]
    # Sin una sesión posterior no hay nada que medir; con un cierre viejo la cifra contaría días de antes.
    if before and day > before[-1][0] and followed_on - before[-1][0] <= GAP and before[-1][1] > 0:
        out["since_pct"] = _pct(last, before[-1][1])
    return out


def watched(user, today=None) -> dict:
    today = today or timezone.now().astimezone(NY).date()
    entries = [
        (entry, ticker)
        for entry in WatchlistEntry.objects.filter(user=user)
        .select_related("instrument")
        .prefetch_related("instrument__identifiers")
        if (ticker := next((i.value for i in entry.instrument.identifiers.all() if i.kind == "TICKER"), None))
    ]
    held = {h.instrument_id for h in load_holdings(user)["holdings"]} if entries else set()
    since = min((e.created_at.astimezone(NY).date() for e, _ in entries), default=today)
    first = min(since, today - YEAR) - 2 * GAP
    bars = _bulk_bars_for([e.instrument_id for e, _ in entries], 10_000, since=first, closes_only=True)
    alerts = defaultdict(list)
    for alert in PriceAlert.objects.filter(
        user=user, active=True, threshold__isnull=False, instrument__in=[e.instrument for e, _ in entries]
    ):
        alerts[alert.instrument_id].append(current_threshold(alert)[0].quantize(PLACES))
    rows = []
    for entry, ticker in entries:
        ins, followed_on = entry.instrument, entry.created_at.astimezone(NY).date()
        found, provider = bars[ins.id]
        closes = [(b["date"], Decimal(str(b["close"])).quantize(PLACES)) for b in found]
        row = {
            "instrument_id": ins.id,
            "ticker": ticker,
            "name": ins.name,
            "currency": ins.currency,
            "held": ins.id in held,
            "sheet": not ins.research_only,
            "followed_on": followed_on,
            "price": None,
            "provider": provider,
            "alerts": sorted(alerts[ins.id]),
        }
        if closes:
            day, last = closes[-1]
            row |= {"price": last, "date": day, "stale": today - day > GAP}
            row |= year_range(closes, last, day) | moves(closes, followed_on)
        else:
            row["reason"] = "no hay cierres guardados"
        rows.append(shown(row))
    return {"rows": sorted(rows, key=lambda r: r["ticker"])}


class WatchedView(APIView):
    def get(self, request):
        return Response(watched(request.user))

    def post(self, request):
        ticker = str(request.data.get("ticker") or "").strip().upper()
        if not ticker or len(ticker) > 20:
            raise serializers.ValidationError({"ticker": "Escribe el símbolo de la emisora."})
        instrument = _find_instrument(ticker)
        if instrument is None:
            raise serializers.ValidationError(
                {
                    "ticker": f"No conozco {ticker}. Búscala en Técnico, carga su historial y vuelve a intentarlo."
                }
            )
        mine = WatchlistEntry.objects.filter(user=request.user)
        if not mine.filter(instrument=instrument).exists() and mine.count() >= MAX_ENTRIES:
            raise serializers.ValidationError({"ticker": f"Puedes seguir hasta {MAX_ENTRIES} emisoras."})
        follow(request.user, instrument)
        return Response(watched(request.user), status=status.HTTP_201_CREATED)
