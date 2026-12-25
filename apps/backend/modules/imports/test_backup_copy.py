"""Dónde se guardan las copias de la base, cuándo se avisa y la copia al abrir (archivos temporales)."""

import os
import sqlite3
import time
from pathlib import Path

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from rest_framework.test import APIClient

from . import backup
from .backup import backup_database, backup_status

URL = "/api/v1/settings/backup"
pytestmark = pytest.mark.skipif(connection.vendor != "sqlite", reason="prueba la copia de un archivo SQLite")


@pytest.fixture
def project(tmp_path, monkeypatch, db, settings):
    """Una base de proyecto ficticia, con el Escritorio en una carpeta temporal que todavía no tiene «backups»."""
    base = tmp_path / "proyecto" / "db.sqlite3"
    base.parent.mkdir()
    con = sqlite3.connect(base)
    con.execute("create table t (x)")
    con.execute("insert into t values (7)")
    con.commit()
    con.close()
    settings.BASE_DIR = base.parent
    monkeypatch.setitem(connection.settings_dict, "NAME", str(base))
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    monkeypatch.delenv("BACKUP_DIR", raising=False)
    return tmp_path


@pytest.fixture
def client(db):
    api = APIClient()
    api.force_authenticate(get_user_model().objects.create_user("copias", password="x"))
    return api


def age(path, days):
    when = time.time() - days * 86400
    os.utime(path, (when, when))


def test_si_borraron_la_carpeta_se_crea_y_no_se_copia_dentro_del_proyecto(project):
    name = backup_database("prueba")
    copy = project / "home" / "Desktop" / "backups" / name
    con = sqlite3.connect(copy)
    assert con.execute("select x from t").fetchone() == (7,)
    con.close()
    assert [p.name for p in (project / "proyecto").iterdir()] == ["db.sqlite3"]


def test_backup_dir_cambia_la_carpeta_y_si_no_se_puede_crear_falla(project, monkeypatch):
    monkeypatch.setenv("BACKUP_DIR", str(project / "otra" / "carpeta"))
    assert (project / "otra" / "carpeta" / backup_database("prueba")).is_file()
    assert backup_status()["where"] == "BACKUP_DIR"
    blocked = project / "archivo"
    blocked.write_text("no es una carpeta")
    monkeypatch.setenv("BACKUP_DIR", str(blocked / "x"))
    with pytest.raises(OSError):
        backup_database("prueba")


def test_una_copia_que_no_pasa_la_verificacion_no_se_queda(project, monkeypatch):
    class Bad(sqlite3.Connection):
        def execute(self, sql, *args):
            if "quick_check" in sql:
                return super().execute("select 'dañada'")
            return super().execute(sql, *args)

    real = sqlite3.connect
    monkeypatch.setattr(backup.sqlite3, "connect", lambda name: real(name, factory=Bad))
    with pytest.raises(sqlite3.DatabaseError):
        backup_database("prueba")
    assert list((project / "home" / "Desktop" / "backups").iterdir()) == []


def test_avisa_si_no_hay_respaldo_o_tiene_mas_de_siete_dias(project, client):
    empty = client.get(URL).json()
    assert (empty["stale"], empty["last"], empty["count"], empty["where"]) == (True, None, 0, "Desktop")
    made = client.post(URL)
    assert made.status_code == 201 and made.json()["stale"] is False and made.json()["count"] == 1
    folder = project / "home" / "Desktop" / "backups"
    age(folder / made.json()["name"], 8)
    assert client.get(URL).json()["stale"] is True
    (folder / "asi-backup-x.asibak").write_bytes(b"cifrado")
    assert client.get(URL).json()["stale"] is False
    (folder / "asi-backup-x.asibak").write_bytes(b"")  # un archivo vacío no es un respaldo
    assert client.get(URL).json()["stale"] is True
    assert str(project) not in str(client.get(URL).json())  # nunca la ruta


def test_un_fallo_al_respaldar_se_explica_sin_rutas(project, client, monkeypatch):
    monkeypatch.setenv("BACKUP_DIR", str(project / "proyecto" / "db.sqlite3" / "x"))
    res = client.post(URL)
    assert res.status_code == 400 and "No se pudo crear" in res.json()["detail"]
    assert str(project) not in res.content.decode()
    assert APIClient().get(URL).status_code in (401, 403)


def test_copia_al_abrir_solo_si_la_ultima_es_vieja(project):
    folder = project / "home" / "Desktop" / "backups"
    call_command("copy_db", "al-abrir", max_age=7)
    call_command("copy_db", "al-abrir", max_age=7)
    first = list(folder.iterdir())
    assert len(first) == 1 and first[0].name.endswith("-al-abrir.sqlite3")
    age(first[0], 8)
    call_command("copy_db", "al-abrir", max_age=7)
    assert len(list(folder.iterdir())) == 2


def test_la_copia_previa_a_migrar_falla_en_vez_de_callar(project, monkeypatch):
    monkeypatch.setenv("BACKUP_DIR", str(project / "proyecto" / "db.sqlite3" / "x"))
    with pytest.raises(CommandError, match="No se pudo copiar"):
        call_command("copy_db", "antes-de-migrar")
    monkeypatch.setattr(connection, "vendor", "postgresql")
    with pytest.raises(CommandError, match="backup_db"):
        call_command("copy_db", "antes-de-migrar")
    call_command("copy_db", "al-abrir", max_age=7)  # no aplica, y no estorba al arrancar


def test_una_instalacion_nueva_no_tiene_nada_que_copiar(project):
    (project / "proyecto" / "db.sqlite3").write_bytes(b"")
    call_command("copy_db", "antes-de-migrar")
    assert not (project / "home").exists()
