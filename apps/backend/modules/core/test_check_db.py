from io import StringIO

import pytest
from django.core.management import CommandError, call_command
from django.db import OperationalError

from modules.core.management.commands import check_db


@pytest.mark.django_db
def test_check_db_dice_que_hay_conexion():
    out = StringIO()
    call_command("check_db", stdout=out)
    assert "Conexión correcta" in out.getvalue()


def test_check_db_explica_el_fallo(monkeypatch):
    class Caida:
        def cursor(self):
            raise OperationalError("connection failed\nno responde")

    monkeypatch.setattr(check_db, "connection", Caida())
    with pytest.raises(CommandError, match="no responde"):
        call_command("check_db")
