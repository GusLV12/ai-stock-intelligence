import pytest
from django.db import connection

from . import backup


@pytest.fixture(autouse=True)
def _copia_previa_simulada(monkeypatch):
    """Contra PostgreSQL la copia previa exige `pg_dump`, `BACKUP_DIR` y clave: aquí se simula."""
    if connection.vendor == "postgresql":
        monkeypatch.setattr(backup, "_postgres_backup", lambda: "asi-backup-prueba.asibak")
