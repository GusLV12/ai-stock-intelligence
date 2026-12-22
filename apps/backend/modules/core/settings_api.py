"""Ajustes: qué está configurado y sesiones abiertas. Nunca devuelve claves, tokens, contactos ni rutas: solo si existen."""

import os

from django.conf import settings
from django.contrib.sessions.models import Session
from django.db import connection
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle
from rest_framework.views import APIView

from modules.assistant.ollama import OllamaClient, OllamaError

from .second_factor import enabled_factor


class SensitiveThrottle(UserRateThrottle):
    """Acciones que piden la contraseña: límite propio para que no sirvan para adivinarla."""

    scope = "sensitive"


def _set(name: str) -> bool:
    return bool(os.getenv(name, "").strip())


def _on(name: str) -> bool:
    return os.getenv(name, "true").strip().lower() not in {"0", "false", "no", "off"}


def _model() -> tuple[bool, str]:
    try:
        client = OllamaClient()
    except (OllamaError, ValueError):
        return False, "La dirección o los límites de Ollama no son válidos."
    return True, f"Modelo {client.model}. Que esté configurado no significa que esté encendido."


def configuration() -> list[dict]:
    model_ok, model_detail = _model()
    auto = os.getenv("MARKET_AUTO_REFRESH", "1") != "0"
    rows = [
        ("Precios: Twelve Data", _set("TWELVE_DATA_API_KEY"), "TWELVE_DATA_API_KEY", "Primera opción para precios."),
        ("Precios: Yahoo (no oficial)", _on("YAHOO_FALLBACK"), "YAHOO_FALLBACK", "Respaldo si falla el anterior."),
        ("Tipo de cambio e INPC: Banxico", _set("BANXICO_TOKEN"), "BANXICO_TOKEN", "FIX diario e INPC mensual."),
        ("Actualización automática de precios", auto, "MARKET_AUTO_REFRESH", "Se aplica al abrir el portafolio."),
        ("Informes financieros: SEC", _set("SEC_CONTACT"), "SEC_CONTACT", "La SEC exige un contacto en cada consulta."),
        ("Asistente local: Ollama", model_ok, "OLLAMA_MODEL", model_detail),
        ("Respaldos cifrados", _set("BACKUP_KEY"), "BACKUP_KEY", "También puede definirse solo al correr el respaldo."),
    ]  # fmt: skip
    return [{"label": a, "configured": b, "variable": c, "detail": d} for a, b, c, d in rows]


def user_sessions(user) -> list[Session]:
    active = Session.objects.filter(expire_date__gt=timezone.now()).order_by("-expire_date")
    return [s for s in active if s.get_decoded().get("_auth_user_id") == str(user.pk)]


class SettingsView(APIView):
    def get(self, request):
        factor = enabled_factor(request.user)
        return Response(
            {
                "username": request.user.get_username(),
                "configuration": configuration(),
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
