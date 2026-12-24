"""Combinaciones de filtros del screener guardadas con un nombre (plan 12.2)."""

from decimal import Decimal

from django.db import transaction
from rest_framework import serializers, status
from rest_framework.exceptions import NotFound
from rest_framework.response import Response
from rest_framework.views import APIView

from .screen_models import SavedScreen
from .screener import ScreenError, parse_params

MAX_SAVED = 50
MAX_NAME = SavedScreen._meta.get_field("name").max_length


def _item(saved):
    return {"id": saved.id, "name": saved.name, "params": saved.params}


class SavedScreensView(APIView):
    def get(self, request):
        return Response([_item(s) for s in SavedScreen.objects.filter(user=request.user)])

    def post(self, request):
        name = request.data.get("name")
        name = name.strip() if isinstance(name, str) else ""
        if not 0 < len(name) <= MAX_NAME:
            raise serializers.ValidationError({"name": f"Escribe un nombre de hasta {MAX_NAME} caracteres."})
        try:
            parsed = parse_params(request.data.get("params"))
        except ScreenError as exc:
            raise serializers.ValidationError({"detail": str(exc)}) from exc
        # La fecha no se guarda: con el tiempo daría resultados viejos sin que se note.
        params = {
            k: str(v) if isinstance(v, Decimal) else v
            for k, v in parsed.items()
            if k != "as_of" and v is not None and v is not False
        }
        if not params:
            raise serializers.ValidationError({"detail": "Elige al menos un filtro antes de guardar."})
        with transaction.atomic():
            mine = SavedScreen.objects.filter(user=request.user)
            saved = mine.filter(name__iexact=name).first()
            created = saved is None
            if created:
                if mine.count() >= MAX_SAVED:
                    raise serializers.ValidationError(
                        {"detail": f"Ya tienes {MAX_SAVED} filtros guardados. Borra alguno."}
                    )
                saved = SavedScreen(user=request.user)
            saved.name, saved.params = name, params
            saved.save()
        return Response(_item(saved), status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)


class SavedScreenDetailView(APIView):
    def delete(self, request, pk):
        deleted, _ = SavedScreen.objects.filter(pk=pk, user=request.user).delete()
        if not deleted:
            raise NotFound("Filtros no encontrados.")
        return Response(status=status.HTTP_204_NO_CONTENT)
