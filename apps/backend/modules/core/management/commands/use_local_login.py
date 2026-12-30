"""Usa en otra base (la de ensayo en Azure) el usuario y la contraseña de la base local.

Lee de la base SQLite solo el nombre y el hash de la contraseña, en modo de lectura. No copia correo, cuentas ni movimientos.
"""

import sqlite3
from contextlib import closing
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Renombra un usuario de esta base con el usuario local y le pone su misma contraseña."

    def add_arguments(self, parser):
        parser.add_argument("username", help="usuario de la base local")
        parser.add_argument("--replaces", default="demo", help="usuario de esta base que toma ese nombre")
        parser.add_argument("--local", default=str(settings.BASE_DIR / "db.sqlite3"))

    def handle(self, *args, username, replaces, local, **options):
        path = Path(local)
        if not path.is_file():
            raise CommandError(f"No existe la base local {path.name}.")
        with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)) as source:
            row = source.execute("SELECT password FROM auth_user WHERE username = ?", [username]).fetchone()
        if row is None:
            raise CommandError(f"La base local no tiene el usuario {username!r}.")
        users = get_user_model().objects
        user = users.filter(username=username).first() or users.filter(username=replaces).first()
        if user is None:
            raise CommandError(f"Esta base no tiene los usuarios {username!r} ni {replaces!r}.")
        user.username, user.password = username, row[0]
        user.save(update_fields=["username", "password"])
        self.stdout.write(f"Listo: en la app entra con {username} y tu contraseña local.")
