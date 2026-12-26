"""Ajustes: qué está configurado y sesiones abiertas. Nunca devuelve claves, tokens, contactos ni rutas: solo si existen."""

import os

from django.conf import settings
from django.contrib.sessions.models import Session
from django.db import connection
from django.utils import timezone
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle
from rest_framework.views import APIView

from modules.assistant.ollama import DEFAULT_MODEL, OllamaClient, OllamaError, validate_model

from . import preferences
from .second_factor import enabled_factor


class SensitiveThrottle(UserRateThrottle):
    """Acciones que piden la contraseña: límite propio para que no sirvan para adivinarla."""

    scope = "sensitive"


def _set(name: str) -> bool:
    return bool(os.getenv(name, "").strip())


def _model() -> tuple[bool, str]:
    try:
        client = OllamaClient(model=preferences.ollama_model())
    except OllamaError as exc:
        return False, str(exc)
    except ValueError:
        return False, "Los límites de Ollama no son válidos."
    return True, f"Modelo {client.model}. Que esté configurado no significa que esté encendido."


def configuration() -> list[dict]:
    model_ok, model_detail = _model()
    rows = [
        ("Precios: Twelve Data", _set("TWELVE_DATA_API_KEY"), "TWELVE_DATA_API_KEY", "Respaldo de Yahoo en la app; en los comandos va primero."),
        ("Precios: Yahoo (no oficial)", preferences.yahoo_enabled(), "YAHOO_FALLBACK", "Precios del momento, historial, intradía y buscador."),
        ("Tipo de cambio e INPC: Banxico", _set("BANXICO_TOKEN"), "BANXICO_TOKEN", "FIX diario e INPC mensual."),
        ("Actualización automática de precios y cierres", preferences.auto_refresh(), "MARKET_AUTO_REFRESH", "Se aplica al abrir el portafolio."),
        ("Informes financieros: SEC", _set("SEC_CONTACT"), "SEC_CONTACT", "La SEC exige un contacto en cada consulta."),
        ("Asistente local: Ollama", model_ok, "OLLAMA_MODEL", model_detail),
        ("Respaldos cifrados", _set("BACKUP_KEY"), "BACKUP_KEY", "También puede definirse solo al correr el respaldo."),
    ]  # fmt: skip
    return [{"label": a, "configured": b, "variable": c, "detail": d} for a, b, c, d in rows]


def user_sessions(user) -> list[Session]:
    active = Session.objects.filter(expire_date__gt=timezone.now()).order_by("-expire_date")
    return [s for s in active if s.get_decoded().get("_auth_user_id") == str(user.pk)]


def _preferences() -> dict:
    return {
        "yahoo": preferences.yahoo_enabled(),
        "auto_refresh": preferences.auto_refresh(),
        "ollama_model": preferences.ollama_model() or DEFAULT_MODEL,
        "changed": preferences.changed(),
    }


class _Preferences(serializers.Serializer):
    yahoo = serializers.BooleanField()
    auto_refresh = serializers.BooleanField()
    ollama_model = serializers.RegexField(
        r"^[A-Za-z0-9][\w.-]*(/[\w.-]+)*(:[\w.-]+)?\Z",
        max_length=100,
        error_messages={"invalid": "Escribe el modelo como en Ollama, por ejemplo qwen3:1.7b."},
    )

    def validate_ollama_model(self, value):
        try:
            validate_model(value)
        except OllamaError as exc:
            raise serializers.ValidationError(str(exc)) from None
        return value


class PreferencesView(APIView):
    """Cambia los ajustes que no son secretos; se aplican desde la siguiente consulta. DELETE vuelve a los del entorno."""

    def post(self, request):
        data = _Preferences(data=request.data)
        data.is_valid(raise_exception=True)
        data = data.validated_data
        preferences.save(
            {
                preferences.YAHOO: "true" if data["yahoo"] else "false",
                preferences.AUTO_REFRESH: "true" if data["auto_refresh"] else "false",
                preferences.MODEL: data["ollama_model"],
            }
        )
        return Response(_preferences())

    def delete(self, request):
        preferences.reset()
        return Response(_preferences())


class SettingsView(APIView):
    def get(self, request):
        factor = enabled_factor(request.user)
        return Response(
            {
                "username": request.user.get_username(),
                "configuration": configuration(),
                "preferences": _preferences(),
                "database": connection.vendor,
                "presentation_currency": "MXN",
                "session_hours": settings.SESSION_COOKIE_AGE // 3600,
                "second_factor": {
                    "enabled": factor is not None,
                    "recovery_left": factor.recovery_codes.count() if factor else 0,
                },
                "other_sessions": sum(
                    s.session_key != request.session.session_key for s in user_sessions(request.user)
                ),
            }
        )


class CloseOtherSessionsView(APIView):
    def post(self, request):
        keys = [
            s.session_key for s in user_sessions(request.user) if s.session_key != request.session.session_key
        ]
        Session.objects.filter(session_key__in=keys).delete()
        return Response({"closed": len(keys)})
