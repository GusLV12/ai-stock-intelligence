import sqlite3
from contextlib import closing

import pytest
from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth.hashers import make_password
from django.core.management import CommandError, call_command

pytestmark = pytest.mark.django_db


@pytest.fixture
def local(tmp_path):
    path = tmp_path / "local.sqlite3"
    with closing(sqlite3.connect(path)) as db:
        db.execute("CREATE TABLE auth_user (username TEXT, password TEXT)")
        db.execute("INSERT INTO auth_user VALUES ('ana', ?)", [make_password("clave-local-9")])
        db.commit()
    return path


def test_el_usuario_de_ensayo_toma_el_acceso_local(local):
    demo = get_user_model().objects.create_user("demo", password="otra-clave-1")
    call_command("use_local_login", "ana", local=str(local))
    assert authenticate(username="ana", password="clave-local-9").pk == demo.pk
    assert authenticate(username="demo", password="otra-clave-1") is None
    call_command("use_local_login", "ana", local=str(local))  # repetirlo no cambia nada
    assert get_user_model().objects.count() == 1


def test_sin_usuario_local_no_cambia_nada(local):
    get_user_model().objects.create_user("demo", password="otra-clave-1")
    with pytest.raises(CommandError, match="no tiene el usuario"):
        call_command("use_local_login", "luis", local=str(local))
    assert authenticate(username="demo", password="otra-clave-1")
