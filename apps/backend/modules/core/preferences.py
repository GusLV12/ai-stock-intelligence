"""Ajustes del servidor que se pueden cambiar desde la pantalla. Solo los que no son secretos: las claves siguen en `.env`.

Lo guardado aquí manda sobre la variable de entorno del mismo nombre; al borrarlo vuelve a valer la variable.
"""

import os
from datetime import datetime

from .models import ServerPreference

YAHOO, AUTO_REFRESH, MODEL = "YAHOO_FALLBACK", "MARKET_AUTO_REFRESH", "OLLAMA_MODEL"
OUTSIDE_BACKUP = "BACKUP_OUTSIDE_LAST"  # no es un ajuste: cuándo se copió la base a otra unidad
NAMES = (YAHOO, AUTO_REFRESH, MODEL)
YAHOO_OFF = "Yahoo está desactivado en Ajustes."
_OFF = {"0", "false", "no", "off"}


def _value(name: str) -> str | None:
    stored = ServerPreference.objects.filter(name=name).values_list("value", flat=True).first()
    return stored if stored is not None else os.getenv(name)


def _on(name: str) -> bool:
    return (_value(name) or "true").strip().lower() not in _OFF


def yahoo_enabled() -> bool:
    return _on(YAHOO)


def auto_refresh() -> bool:
    return _on(AUTO_REFRESH)


def ollama_model() -> str | None:
    """None: que el cliente use su valor por omisión."""
    return (_value(MODEL) or "").strip() or None


def last_outside_backup() -> datetime | None:
    stored = ServerPreference.objects.filter(name=OUTSIDE_BACKUP).values_list("value", flat=True).first()
    return datetime.fromisoformat(stored) if stored else None


def save(values: dict[str, str]) -> None:
    for name, value in values.items():
        ServerPreference.objects.update_or_create(name=name, defaults={"value": value})


def reset() -> None:
    ServerPreference.objects.filter(name__in=NAMES).delete()


def changed() -> bool:
    return ServerPreference.objects.filter(name__in=NAMES).exists()
