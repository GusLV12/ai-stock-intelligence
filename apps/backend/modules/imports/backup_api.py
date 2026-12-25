"""Respaldos desde Ajustes: cuándo fue el último y crear uno ahora."""

import sqlite3

from rest_framework import serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView

from .backup import backup_database, backup_status


class BackupView(APIView):
    def get(self, request):
        return Response(backup_status())

    def post(self, request):
        try:
            name = backup_database("manual")
        except (sqlite3.Error, OSError) as exc:
            raise serializers.ValidationError(
                {
                    "detail": "No se pudo crear el respaldo. Revisa que la carpeta exista y que haya espacio en el disco."
                }
            ) from exc
        if name is None:
            raise serializers.ValidationError({"detail": "No hay un archivo de base que copiar."})
        return Response({**backup_status(), "name": name}, status=status.HTTP_201_CREATED)
