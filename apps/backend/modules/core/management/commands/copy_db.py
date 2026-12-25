"""Copia sin cifrar de la base local, en la misma carpeta que usa la app. La llama `iniciar.ps1`."""

import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from modules.imports.backup import backup_database, backup_status


class Command(BaseCommand):
    help = "Copia la base SQLite a la carpeta de respaldos y la verifica."

    def add_arguments(self, parser):
        parser.add_argument("label", help="Motivo, al final del nombre: antes-de-migrar, al-abrir…")
        parser.add_argument(
            "--max-age", type=int, help="Copiar solo si el último respaldo tiene más de estos días."
        )

    def handle(self, *args, **o):
        if connection.vendor != "sqlite":
            if o["max_age"] is not None:
                return  # con PostgreSQL los respaldos periódicos son los de `backup_db`
            raise CommandError("Esta copia es solo para SQLite. Respalda con backup_db.")
        base = Path(str(connection.settings_dict["NAME"]))
        if not base.is_file() or not base.stat().st_size:
            return  # instalación nueva: no hay nada que copiar
        try:
            if o["max_age"] is not None:
                last = backup_status()["last"]
                if last and datetime.now(UTC) - last <= timedelta(days=o["max_age"]):
                    return
            name = backup_database(o["label"])
        except (sqlite3.Error, OSError) as exc:
            raise CommandError(f"No se pudo copiar la base: {exc}") from exc
        self.stdout.write(f"Copia de la base: {name}")
