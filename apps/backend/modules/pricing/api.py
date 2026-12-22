import os
from datetime import date, datetime, timedelta
from decimal import Decimal

from django.core.cache import cache
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.exceptions import NotFound
from rest_framework.response import Response
from rest_framework.views import APIView

from modules.core.preferences import auto_refresh, yahoo_enabled
from modules.core.requests import as_id
from modules.instruments.models import Instrument
from modules.technical.quotes import Quote, latest_quote

from .models import FxRate, MarketPrice
from .providers import BanxicoFixProvider, ProviderError, TwelveDataProvider, YahooProvider, reserve_provider
from .refresh import refresh_fx, refresh_prices
from .services import PricingError, latest_fx, record_fx, record_price

MANUAL = "MANUAL"  # por API solo se aceptan observaciones manuales: la procedencia no se falsifica
FX_MIN_INTERVAL = timedelta(minutes=5)
PRICE_MIN_SECONDS = 300


def _price_data(instrument_id: int, mp: MarketPrice | Quote):
    return {
        "instrument": instrument_id,
        "price": format(mp.price.normalize(), "f"),
        "currency": mp.currency,
        "provider": mp.provider,
        "observed_at": mp.observed_at,
        "age_hours": round((timezone.now() - mp.observed_at).total_seconds() / 3600, 1),
    }


def _fx_data(fx: FxRate):
    return {
        "pair": f"{fx.base}/{fx.quote}",
        "rate": format(fx.rate.normalize(), "f"),
        "provider": fx.provider,
        "observed_at": fx.observed_at,
        "age_hours": round((timezone.now() - fx.observed_at).total_seconds() / 3600, 1),
    }


def _parse_when(raw):
    try:
        when = datetime.fromisoformat(str(raw))
    except ValueError as exc:
        raise serializers.ValidationError({"observed_at": "Fecha ISO 8601 inválida."}) from exc
    if when.tzinfo is None:
        raise serializers.ValidationError({"observed_at": "Debe incluir zona horaria."})
    if when > timezone.now():
        raise serializers.ValidationError({"observed_at": "No puede estar en el futuro."})
    return when


def _parse_decimal(raw, field):
    try:
        d = Decimal(str(raw))
    except Exception as exc:
        raise serializers.ValidationError({field: "Número inválido."}) from exc
    if not d.is_finite():
        raise serializers.ValidationError({field: "Número inválido."})
    return d


class PricesView(APIView):
    def get(self, request):
        if inst_id := as_id(request.query_params.get("instrument"), "instrument"):
            ins = Instrument.objects.filter(pk=inst_id, research_only=False).first()
            mp = latest_quote(ins) if ins else None
            if mp is None:
                raise NotFound("Sin precio registrado para ese instrumento.")
            return Response(_price_data(ins.id, mp))
        out = [
            _price_data(ins.id, mp)
            for ins in Instrument.objects.filter(research_only=False).order_by("id")
            if (mp := latest_quote(ins)) is not None
        ]
        return Response(out)

    def post(self, request):
        ident = as_id(request.data.get("instrument"), "instrument")
        ins = Instrument.objects.filter(pk=ident, research_only=False).first()
        if ins is None:
            raise serializers.ValidationError({"instrument": "Instrumento no encontrado."})
        price = _parse_decimal(request.data.get("price"), "price")
        when = _parse_when(request.data.get("observed_at"))
        try:
            mp, created = record_price(ins, price, MANUAL, when)
        except PricingError as exc:
            raise serializers.ValidationError({"detail": str(exc)}) from exc
        return Response(
            _price_data(ins.id, mp), status=status.HTTP_201_CREATED if created else status.HTTP_200_OK
        )


class FxView(APIView):
    def get(self, request):
        base, quote = request.query_params.get("base", "USD"), request.query_params.get("quote", "MXN")
        fx = latest_fx(base, quote)
        if fx is None:
            raise NotFound("Sin tipo de cambio registrado para ese par.")
        return Response(_fx_data(fx))

    def post(self, request):
        rate = _parse_decimal(request.data.get("rate"), "rate")
        when = _parse_when(request.data.get("observed_at"))
        try:
            fx, created = record_fx(
                str(request.data.get("base", "")), str(request.data.get("quote", "")), rate, MANUAL, when
            )
        except PricingError as exc:
            raise serializers.ValidationError({"detail": str(exc)}) from exc
        return Response(_fx_data(fx), status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)


class FxRefreshView(APIView):
    """Trae USD/MXN del momento: Yahoo (casi en tiempo real, no oficial) y, si falla, el FIX de Banxico.
    Como mucho una consulta cada FX_MIN_INTERVAL; `MARKET_AUTO_REFRESH=0` la apaga (pruebas)."""

    def post(self, request):
        recent = FxRate.objects.filter(
            base="USD", quote="MXN", created_at__gte=timezone.now() - FX_MIN_INTERVAL
        ).exclude(provider=MANUAL)
        if not auto_refresh() or recent.exists():
            return Response({"updated": False})
        chain = [YahooProvider()] if yahoo_enabled() else []
        if token := os.getenv("BANXICO_TOKEN", "").strip():
            chain.append(BanxicoFixProvider(token))
        if not chain:
            return Response({"updated": False})
        result = refresh_fx(chain)
        if not result["ok"]:
            return Response({"updated": False, "error": "No se pudo consultar el tipo de cambio."})
        return Response({"updated": result["created"], **_fx_data(latest_fx("USD", "MXN"))})


class PriceRefreshView(APIView):
    """Precios del momento de las emisoras con posición: Yahoo (no oficial) y, si falla, Twelve Data.
    Como mucho una ronda cada PRICE_MIN_SECONDS, también con el mercado cerrado."""

    def post(self, request):
        if not auto_refresh() or not cache.add("market-price-refresh", 1, PRICE_MIN_SECONDS):
            return Response({"updated": 0})
        chain = [YahooProvider()] if yahoo_enabled() else []
        if key := os.getenv("TWELVE_DATA_API_KEY", "").strip():
            chain.append(TwelveDataProvider(key))
        if not chain:
            return Response({"updated": 0})
        result = refresh_prices(chain)
        return Response({"updated": len(result["updated"]), "failed": len(result["failed"])})


class HistoricalFixView(APIView):
    """FIX de una fecha exacta; referencia, sin decidir el tipo de cambio fiscal."""

    def post(self, request):
        try:
            day = date.fromisoformat(str(request.data.get("date", "")))
        except ValueError as exc:
            raise serializers.ValidationError({"date": "Usa una fecha AAAA-MM-DD."}) from exc
        if day > timezone.localdate():
            raise serializers.ValidationError({"date": "No se puede consultar una fecha futura."})
        cached = FxRate.objects.filter(
            base="USD", quote="MXN", provider="BANXICO_FIX", observed_at__date=day
        ).first()
        if cached is None:
            token = os.getenv("BANXICO_TOKEN", "").strip()
            if not token:
                return Response(
                    {"available": False, "requested_date": day, "reason": "Falta configurar Banxico."}
                )
            try:
                reserve_provider("BANXICO_FIX")
                rate, observed = BanxicoFixProvider(token).fetch_fix_for_date(day)
                cached, _ = record_fx("USD", "MXN", rate, "BANXICO_FIX", observed)
            except ProviderError:
                return Response(
                    {
                        "available": False,
                        "requested_date": day,
                        "reason": "Banxico no devolvió un dato verificable para esta fecha.",
                    }
                )
        return Response(
            {
                "available": True,
                "requested_date": day,
                **_fx_data(cached),
                "note": "FIX determinado en la fecha indicada. No identifica la publicación en DOF ni el tipo fiscal aplicable.",
            }
        )
