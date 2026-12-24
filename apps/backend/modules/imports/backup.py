"""Copia de la base antes de que una acción de la app reescriba el libro."""

import os
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from django.conf import settings
from django.db import connection

from modules.core.backup import BackupError, create_backup, verify_backup


def backup_database(label: str) -> str | None:
    """Devuelve el nombre del respaldo, o None si es una base SQLite en memoria.

    La base del proyecto se copia a `BACKUP_DIR` o a `Desktop/backups`; cualquier otra (pruebas, ensayos sobre
    una copia) se copia a su lado. Con PostgreSQL se crea el respaldo cifrado de `backup_db` en `BACKUP_DIR`. Si la
    copia falla se propaga el error: sin respaldo no se escribe.
    """
    if connection.vendor == "postgresql":
        return _postgres_backup()
    name = str(connection.settings_dict["NAME"])
    if connection.vendor != "sqlite" or not Path(name).is_file():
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


def _postgres_backup() -> str:
    folder = os.getenv("BACKUP_DIR")
    if not folder:
        raise OSError("Falta BACKUP_DIR: no hay dónde guardar el respaldo previo.")
    try:
        path = create_backup(folder)
        if not verify_backup(path)["ok"]:
            path.unlink(missing_ok=True)
            raise OSError("El respaldo previo no pasó la verificación.")
    except BackupError as exc:
        raise OSError(str(exc)) from exc
    return path.name
