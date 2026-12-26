"""Copias de la base: antes de que una acción reescriba el libro, al abrir la app o a petición tuya."""

import ctypes
import os
import shutil
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

from django.conf import settings
from django.db import connection

from modules.core import preferences
from modules.core.backup import BackupError, create_backup, verify_backup

STALE = timedelta(days=7)
PATTERNS = ("db-*.sqlite3", "asi-backup-*.asibak")
REMOVABLE, FIXED = 2, 3  # GetDriveTypeW


class DriveUnavailable(OSError):
    """La unidad pedida no está conectada o no es de las que se ofrecen."""


class NoSpace(OSError):
    """No hay espacio holgado para la copia."""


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
    return _copy_to(folder, label).name


def _copy_to(folder: Path, label: str) -> Path:
    """Copia la base SQLite a la carpeta y la verifica; una copia que falla no se queda ni pisa a otra."""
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
    return target


def other_drives() -> dict[str, Path]:
    """Unidades conectadas que no son la del sistema ni la de la base (Windows). Un disco USB se anuncia como fijo."""
    if os.name != "nt" or connection.vendor != "sqlite" or backup_folder() is None:
        return {}
    used = {
        Path(str(connection.settings_dict["NAME"])).resolve().drive,
        Path.home().drive,
        os.getenv("SystemDrive", "C:"),
    }
    used = {drive.upper() for drive in used}
    return {
        root[0].upper(): Path(root)
        for root in os.listdrives()
        if root[:2].upper() not in used and ctypes.windll.kernel32.GetDriveTypeW(root) in (REMOVABLE, FIXED)
    }


def outside_status() -> dict:
    """Unidades donde se puede dejar una copia y cuándo se hizo la última, aunque la unidad ya no esté conectada."""
    drives = []
    for letter, root in other_drives().items():
        try:
            free = shutil.disk_usage(root).free
            dates = [p.stat().st_mtime for p in (root / "backups").glob("db-*.sqlite3") if p.stat().st_size]
        except OSError:  # lector de tarjetas vacío o unidad que no responde
            continue
        last = datetime.fromtimestamp(max(dates), UTC) if dates else None
        drives.append({"drive": letter, "free_bytes": free, "last": last})
    return {"last": preferences.last_outside_backup(), "drives": drives}


def backup_outside(letter: str) -> str:
    """Copia la base a `backups` en otra unidad. Solo a petición: la copia no va cifrada."""
    root = other_drives().get(letter.upper())
    if root is None:
        raise DriveUnavailable
    if shutil.disk_usage(root).free < Path(str(connection.settings_dict["NAME"])).stat().st_size * 2:
        raise NoSpace
    target = _copy_to(root / "backups", "fuera")
    preferences.save({preferences.OUTSIDE_BACKUP: datetime.now(UTC).isoformat()})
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
