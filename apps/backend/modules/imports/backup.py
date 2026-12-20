"""Copia de la base SQLite antes de que una acción de la app reescriba el libro."""

import os
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from django.conf import settings
from django.db import connection


def backup_database(label: str) -> str | None:
    """Devuelve el nombre del respaldo, o None si la base no es un archivo SQLite.

    La base del proyecto se copia a `BACKUP_DIR` o a `Desktop/backups`; cualquier otra (pruebas, ensayos sobre
    una copia) se copia a su lado. Si la copia falla se propaga el error: sin respaldo no se escribe.
    """
    name = str(connection.settings_dict["NAME"])
    if connection.vendor != "sqlite" or "memory" in name or not Path(name).is_file():
        return None
    folder = Path(name).parent
    if folder.resolve() == Path(settings.BASE_DIR).resolve():
        preferred = Path(os.getenv("BACKUP_DIR") or Path.home() / "Desktop" / "backups")
        if preferred.is_dir():
            folder = preferred
    target = folder / f"db-{datetime.now(UTC).astimezone():%Y-%m-%d_%H%M%S}-{label}.sqlite3"
    source, copy = sqlite3.connect(name), sqlite3.connect(target)
    try:
        source.backup(copy)
    except sqlite3.Error:
        copy.close()
        target.unlink(missing_ok=True)  # una copia a medias no es un respaldo
        raise
    finally:
        copy.close()
        source.close()
    return target.name
