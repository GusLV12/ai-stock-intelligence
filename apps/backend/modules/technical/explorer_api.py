"""Exploración de cierres guardados y anotaciones personales del gráfico."""

import math
from decimal import ROUND_HALF_EVEN, Decimal
from itertools import pairwise

from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework import serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView

from modules.core.requests import as_id
from modules.instruments.models import Instrument, InstrumentIdentifier

from . import indicators as ind
from .api import DEFAULT_DAYS, _bulk_bars_for, _freshness, _held_instrument_ids
from .chart_events import _n
from .models import ChartDrawing
from .split_view import split_events


class FilterSerializer(serializers.Serializer):
    universe = serializers.ChoiceField(choices=["portfolio", "research"], default="portfolio")
    currency = serializers.RegexField(r"^[A-Z]{3}$", default="USD")
    min_price = serializers.DecimalField(max_digits=20, decimal_places=4, min_value=0, required=False)
    max_price = serializers.DecimalField(max_digits=20, decimal_places=4, min_value=0, required=False)
    min_volume = serializers.FloatField(min_value=0, required=False)
    rsi_min = serializers.FloatField(min_value=0, max_value=100, required=False)
    rsi_max = serializers.FloatField(min_value=0, max_value=100, required=False)
    ema = serializers.ChoiceField(choices=["above", "below"], required=False)
    max_age = serializers.IntegerField(min_value=0, max_value=36500, required=False)

    def validate(self, attrs):
        for key in ("min_volume", "rsi_min", "rsi_max"):
            if key in attrs and not math.isfinite(attrs[key]):
                raise serializers.ValidationError({key: "Debe ser un número finito."})
        for lo, hi in (("min_price", "max_price"), ("rsi_min", "rsi_max")):
            if lo in attrs and hi in attrs and attrs[lo] > attrs[hi]:
                raise serializers.ValidationError({lo: "El mínimo no puede superar al máximo."})
        return attrs


class ExplorerView(APIView):
    def get(self, request):
        ser = FilterSerializer(data=request.query_params)
        ser.is_valid(raise_exception=True)
        f = ser.validated_data
        held_ids = _held_instrument_ids(request.user) if f["universe"] == "portfolio" else set()
        instruments = Instrument.objects.filter(currency=f["currency"])
        instruments = (
            instruments.filter(id__in=held_ids)
            if f["universe"] == "portfolio"
            else instruments.filter(research_only=True)
        )
        idents = (
            InstrumentIdentifier.objects.filter(kind="TICKER", instrument__in=instruments)
            .select_related("instrument")
            .order_by("value", "instrument_id")
        )
        idents = list(idents)
        histories = _bulk_bars_for({ident.instrument_id for ident in idents}, DEFAULT_DAYS)
        seen, rows, unavailable = set(), [], []
        for ident in idents:
            if ident.instrument_id in seen:
                continue
            seen.add(ident.instrument_id)
            bars, provider = histories[ident.instrument_id]
            if len(bars) < 2:
                unavailable.append(
                    {
                        "instrument_id": ident.instrument_id,
                        "ticker": ident.value,
                        "reason": "Sin historial suficiente.",
                    }
                )
                continue
            closes = [b["close"] for b in bars]
            last = closes[-1]
            freshness = _freshness(bars, provider)
            rsi = ind.rsi(closes, 14)[-1]
            ema50, ema200 = ind.ema(closes, 50)[-1], ind.ema(closes, 200)[-1]
            volumes = [b["volume"] for b in bars[-20:]]
            avg_volume = (
                sum(volumes) / 20 if len(volumes) == 20 and all(v is not None for v in volumes) else None
            )
            missing = []
            if "min_volume" in f and avg_volume is None:
                missing.append("volumen")
            if ("rsi_min" in f or "rsi_max" in f) and rsi is None:
                missing.append("RSI")
            if "ema" in f and (ema50 is None or ema200 is None):
                missing.append("EMA 50/200")
            if missing:
                unavailable.append(
                    {
                        "instrument_id": ident.instrument_id,
                        "ticker": ident.value,
                        "reason": "Faltan datos: " + ", ".join(missing),
                    }
                )
                continue
            if ("min_price" in f and Decimal(str(last)) < f["min_price"]) or (
                "max_price" in f and Decimal(str(last)) > f["max_price"]
            ):
                continue
            if "min_volume" in f and avg_volume < f["min_volume"]:
                continue
            if ("rsi_min" in f and rsi < f["rsi_min"]) or ("rsi_max" in f and rsi > f["rsi_max"]):
                continue
            if (
                f.get("ema") == "above"
                and not ema50 > ema200
                or f.get("ema") == "below"
                and not ema50 < ema200
            ):
                continue
            if "max_age" in f and freshness["age_days"] > f["max_age"]:
                continue
            rows.append(
                {
                    "instrument_id": ident.instrument_id,
                    "ticker": ident.value,
                    "name": ident.instrument.name,
                    "currency": ident.instrument.currency,
                    "last_close": last,
                    "change_pct": (last / closes[-2] - 1) * 100 if closes[-2] else None,
                    "rsi": rsi,
                    "avg_volume_shares": avg_volume,
                    "freshness": freshness,
                }
            )
        return Response(
            {
                "rows": rows,
                "unavailable": unavailable,
                "note": "Cierres históricos; no son tiempo real ni recomendaciones.",
            }
        )


MAX_BRUSH_POINTS = 300
# Patrones que el usuario traza a mano y los puntos de cada uno (los mismos que PATTERNS en chartLayers.js).
PATTERN_POINTS = {"head_shoulders": 7, "double": 5, "abcd": 4, "xabcd": 5, "elliott": 6}


class PointSerializer(serializers.Serializer):
    time = serializers.DateField()
    price = serializers.DecimalField(max_digits=24, decimal_places=8, min_value=Decimal("0.00000001"))


class DrawingSerializer(serializers.ModelSerializer):
    points = PointSerializer(many=True, allow_empty=False)
    instrument_id = serializers.PrimaryKeyRelatedField(source="instrument", queryset=Instrument.objects.all())

    class Meta:
        model = ChartDrawing
        fields = ["id", "instrument_id", "kind", "points", "text", "created_at"]
        read_only_fields = ["id", "created_at"]

    def validate(self, attrs):
        points = attrs["points"]
        kind = attrs["kind"]
        attrs["text"] = (attrs.get("text") or "").strip()
        if kind == "note" and not attrs["text"]:
            raise serializers.ValidationError({"text": "Escribe qué pasó ese día."})
        if kind == "text" and not attrs["text"]:
            raise serializers.ValidationError({"text": "Escribe el texto."})
        if kind == "pattern":
            expected = PATTERN_POINTS.get(attrs["text"])
            if expected is None:
                raise serializers.ValidationError({"text": "Elige uno de los patrones disponibles."})
            if len(points) != expected:
                raise serializers.ValidationError({"points": f"Ese patrón necesita {expected} puntos."})
            days = [p["time"] for p in points]
            if any(a >= b for a, b in pairwise(days)):
                raise serializers.ValidationError(
                    {"points": "Cada punto del patrón debe ser posterior al anterior."}
                )
            attrs["points"] = [{"time": p["time"].isoformat(), "price": str(p["price"])} for p in points]
            return attrs
        if kind not in ("note", "text"):
            attrs["text"] = ""
        if kind == "brush":
            if not 2 <= len(points) <= MAX_BRUSH_POINTS:
                raise serializers.ValidationError(
                    {"points": f"Un trazo necesita entre 2 y {MAX_BRUSH_POINTS} puntos."}
                )
            # a mano alzada: vale volver atrás o quedarse en el mismo día, así que se guarda en el orden del trazo
            attrs["points"] = [{"time": p["time"].isoformat(), "price": str(p["price"])} for p in points]
            return attrs
        if len(points) != {"trend": 2, "fib": 2, "ray": 2, "channel": 3, "projection": 3}.get(kind, 1):
            raise serializers.ValidationError(
                {
                    "points": "Se necesita un punto para un nivel, una nota o un texto, dos para una línea, un rayo o "
                    "Fibonacci, y tres para un canal o una proyección."
                }
            )
        if len(points) >= 2 and points[0]["time"] == points[1]["time"]:
            raise serializers.ValidationError({"points": "Los puntos deben tener fechas distintas."})
        if kind == "projection":
            start, end = sorted(points[:2], key=lambda p: p["time"])
            if points[2]["time"] < end["time"]:
                raise serializers.ValidationError(
                    {"points": "La proyección empieza en el final del movimiento o después."}
                )
            if points[2]["price"] + end["price"] - start["price"] <= 0:
                raise serializers.ValidationError(
                    {"points": "Repetir ese movimiento daría un precio de cero o menos."}
                )
        attrs["points"] = [
            {"time": p["time"].isoformat(), "price": str(p["price"])}
            # el tercer punto (paralela del canal, arranque de la proyección) va aparte: no se ordena con los de la línea base
            for p in [*sorted(points[:2], key=lambda p: p["time"]), *points[2:]]
        ]
        return attrs


def _in_current_base(drawings: list[dict], instrument_id: int) -> list[dict]:
    """Lleva a la base actual los precios de lo trazado antes de un split, como las velas. Lo guardado no cambia."""
    if not drawings:
        return drawings
    days = [timezone.localtime(parse_datetime(d["created_at"])).date() for d in drawings]
    events = split_events(instrument_id, min(days))
    for drawing, created in zip(drawings, days, strict=True):
        ratio = math.prod((r for day, r in events if day > created), start=Decimal(1))
        if ratio != 1:
            drawing["split_ratio"] = _n(ratio)
            for point in drawing["points"]:
                price = Decimal(point["price"]) / ratio
                point["price"] = _n(price.quantize(Decimal("1e-8"), rounding=ROUND_HALF_EVEN))
    return drawings


class DrawingsView(APIView):
    def get(self, request):
        instrument_id = as_id(request.query_params.get("instrument_id"), "instrument_id")
        if instrument_id is None:
            raise serializers.ValidationError({"instrument_id": "Indica un instrumento."})
        drawings = ChartDrawing.objects.filter(user=request.user, instrument_id=instrument_id)
        return Response(_in_current_base(list(DrawingSerializer(drawings, many=True).data), instrument_id))

    def post(self, request):
        ser = DrawingSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        drawing = ser.save(user=request.user)
        return Response(DrawingSerializer(drawing).data, status=status.HTTP_201_CREATED)


class DrawingDetailView(APIView):
    def delete(self, request, pk):
        get_object_or_404(ChartDrawing, pk=pk, user=request.user).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
