"""Copias de la base: antes de que una acción reescriba el libro, al abrir la app o a petición tuya."""

import os
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

from django.conf import settings
from django.db import connection

from modules.core.backup import BackupError, create_backup, verify_backup

STALE = timedelta(days=7)
PATTERNS = ("db-*.sqlite3", "asi-backup-*.asibak")


def backup_folder() -> Path | None:
    """`BACKUP_DIR` o `Desktop/backups` para la base del proyecto; otra base se copia a su lado. None si no hay dónde."""
    if connection.vendor == "postgresql":
        return Path(os.environ["BACKUP_DIR"]) if os.getenv("BACKUP_DIR") else None
    base = Path(str(connection.settings_dict["NAME"]))
    if connection.vendor != "sqlite" or not base.is_file():
        return None
    if base.parent.resolve() != Path(settings.BASE_DIR).resolve():
        return base.parent
    return Path(os.getenv("BACKUP_DIR") or Path.home() / "Desktop" / "backups")


def backup_status(now: datetime | None = None) -> dict:
    """Último respaldo que sigue en la carpeta. No dice la ruta: solo dónde buscarla."""
    folder = backup_folder()
    dates = []
    if folder:
        for pattern in PATTERNS:
            for path in folder.glob(pattern):
                info = path.stat()
                if info.st_size:
                    dates.append(datetime.fromtimestamp(info.st_mtime, UTC))
    last = max(dates, default=None)
    where = "BACKUP_DIR" if os.getenv("BACKUP_DIR") else "Desktop"
    if (
        folder
        and connection.vendor == "sqlite"
        and folder.resolve() == Path(connection.settings_dict["NAME"]).parent.resolve()
    ):
        where = "database"
    return {
        "available": folder is not None,
        "where": where,
        "count": len(dates),
        "last": last,
        "stale": folder is not None and (last is None or (now or datetime.now(UTC)) - last > STALE),
    }


def backup_database(label: str) -> str | None:
    """Devuelve el nombre del respaldo, o None si es una base SQLite en memoria.

    La carpeta es la de `backup_folder` y se crea si no existe. Con PostgreSQL se crea el respaldo cifrado de
    `backup_db` en `BACKUP_DIR`. Si la copia falla se propaga el error: sin respaldo no se escribe.
    """
    if connection.vendor == "postgresql":
        return _postgres_backup()
    folder = backup_folder()
    if folder is None:
        return None
    name = str(connection.settings_dict["NAME"])
    folder.mkdir(parents=True, exist_ok=True)
    stem = f"db-{datetime.now(UTC).astimezone():%Y-%m-%d_%H%M%S}-{label}"
    target, n = folder / f"{stem}.sqlite3", 2
    while target.exists():  # dos copias en el mismo segundo: ninguna pisa a la otra
        target, n = folder / f"{stem}-{n}.sqlite3", n + 1
    source, copy = sqlite3.connect(name), sqlite3.connect(target)
    try:
        source.backup(copy)
        if copy.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise sqlite3.DatabaseError("La copia no pasó la verificación.")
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
