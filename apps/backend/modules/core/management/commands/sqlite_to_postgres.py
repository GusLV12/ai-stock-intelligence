"""Pasa un archivo SQLite a la base PostgreSQL configurada, que debe estar migrada y vacía, y compara las dos."""

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from modules.core.sqlite_to_postgres import TransferError, compare, load


class Command(BaseCommand):
    help = "Copia un archivo SQLite a la base PostgreSQL configurada y comprueba que quedó igual."

    def add_arguments(self, parser):
        parser.add_argument("sqlite", help="archivo SQLite de origen; solo se lee")
        parser.add_argument("--solo-comparar", action="store_true", help="No escribe nada.")

    def handle(self, *args, sqlite, solo_comparar, **options):
        try:
            with transaction.atomic():  # si no coinciden, no se guarda nada
                if not solo_comparar:
                    load(sqlite)
                tables, rows = compare(sqlite)
        except TransferError as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(f"Idénticas, celda por celda: {tables} tablas y {rows} filas.")
