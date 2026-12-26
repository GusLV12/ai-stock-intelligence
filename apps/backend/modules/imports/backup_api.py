"""Respaldos desde Ajustes: cuándo fue el último, crear uno ahora y dejar una copia en otra unidad."""

import sqlite3

from rest_framework import serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView

from .backup import (
    DriveUnavailable,
    NoSpace,
    backup_database,
    backup_outside,
    backup_status,
    outside_status,
)


class _Target(serializers.Serializer):
    drive = serializers.RegexField(r"^[A-Za-z]\Z", required=False)


def _status() -> dict:
    return {**backup_status(), "outside": outside_status()}


class BackupView(APIView):
    def get(self, request):
        return Response(_status())

    def post(self, request):
        target = _Target(data=request.data)
        target.is_valid(raise_exception=True)
        drive = target.validated_data.get("drive")
        try:
            name = backup_outside(drive) if drive else backup_database("manual")
        except DriveUnavailable as exc:
            raise serializers.ValidationError(
                {"detail": f"La unidad {drive.upper()}: no está conectada. Conéctala y vuelve a intentarlo."}
            ) from exc
        except NoSpace as exc:
            raise serializers.ValidationError(
                {"detail": f"No hay espacio suficiente en la unidad {drive.upper()}:."}
            ) from exc
        except (sqlite3.Error, OSError) as exc:
            where = (
                "la unidad siga conectada y permita escribir"
                if drive
                else "la carpeta exista y que haya espacio en el disco"
            )
            raise serializers.ValidationError(
                {"detail": f"No se pudo crear el respaldo. Revisa que {where}."}
            ) from exc
        if name is None:
            raise serializers.ValidationError({"detail": "No hay un archivo de base que copiar."})
        return Response({**_status(), "name": name}, status=status.HTTP_201_CREATED)
