"""Comprueba que se pueda entrar a la base configurada y dice cuál es, si va cifrada y cuánto tarda una consulta."""

import time

from django.core.management.base import BaseCommand, CommandError
from django.db import OperationalError, connection


class Command(BaseCommand):
    help = "Prueba la conexión con la base (no escribe nada)."
    requires_system_checks = []

    def handle(self, *args, **options):
        try:
            with connection.cursor() as cur:
                cur.execute("SELECT 1")
                start = time.perf_counter()
                cur.execute("SELECT 1")
                cur.fetchone()
                ms = (time.perf_counter() - start) * 1000
                secure = "archivo local"
                if connection.vendor == "postgresql":
                    cur.execute("SELECT ssl FROM pg_stat_ssl WHERE pid = pg_backend_pid()")
                    secure = "cifrada" if cur.fetchone()[0] else "SIN CIFRAR"
        except OperationalError as exc:
            raise CommandError(f"No se pudo conectar: {str(exc).strip().splitlines()[-1]}") from exc
        self.stdout.write(f"Conexión correcta: {connection.vendor}, {secure}, {ms:.0f} ms por consulta.")
