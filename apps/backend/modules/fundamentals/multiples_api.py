"""Múltiplos de las emisoras en cartera y descarga de estados financieros anuales."""

from datetime import datetime

from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import NotFound
from rest_framework.response import Response
from rest_framework.views import APIView

from modules.core.preferences import auto_refresh, yahoo_enabled
from modules.instruments.models import Instrument
from modules.technical.api import _held_instrument_ids

from .multiples import for_instrument
from .refresh import run_batch
from .statements import fair_value_inputs

BATCH = 4  # por petición: el intermediario web corta las respuestas largas


def _held(user) -> list[tuple[str, Instrument]]:
    rows = Instrument.objects.filter(id__in=_held_instrument_ids(user)).prefetch_related("identifiers")
    return sorted(
        ((next((i.value for i in r.identifiers.all() if i.kind == "TICKER"), r.name), r) for r in rows),
        key=lambda pair: (pair[0], pair[1].id),
    )


class MultiplesView(APIView):
    def get(self, request):
        return Response([for_instrument(instrument, ticker) for ticker, instrument in _held(request.user)])


class MultiplesRefreshView(APIView):
    """Trae los estados anuales de unas cuantas emisoras del catálogo; la pantalla repite hasta que `remaining` llega a 0.

    Con `auto` (al abrir la pantalla) solo las que llevan 30 días sin consultarse y si la actualización automática está
    encendida. Sin él, todas las no consultadas desde `since`, la hora en que se pulsó el botón."""

    def post(self, request):
        data = request.data if isinstance(request.data, dict) else {}
        if data.get("auto") is True:
            if not (auto_refresh() and yahoo_enabled()):
                return Response({"done": 0, "stopped": None, "retry_after": 0, "remaining": 0})
            return Response(run_batch(BATCH))
        try:
            since = datetime.fromisoformat(str(data.get("since")))
        except ValueError:
            raise serializers.ValidationError({"since": "Indica la hora de inicio en formato ISO."}) from None
        if timezone.is_naive(since):
            raise serializers.ValidationError({"since": "Debe traer zona horaria."})
        return Response(run_batch(BATCH, before=min(since, timezone.now())))


class FairValueInputsView(APIView):
    """Datos de los estados que se pueden copiar al formulario de Fair Value. Crecimiento y tasas los pone el usuario."""

    def get(self, request, pk):
        instrument = Instrument.objects.filter(pk=pk, research_only=False).first()
        if instrument is None:
            raise NotFound("Instrumento no encontrado.")
        return Response(fair_value_inputs(instrument))
