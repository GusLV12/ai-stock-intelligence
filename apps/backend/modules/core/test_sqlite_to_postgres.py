"""El paso completo a PostgreSQL se ensaya con `subir-azure.ps1`: la suite corre en SQLite."""

import json
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from django.core.management import CommandError, call_command

from modules.core.sqlite_to_postgres import NORMALIZE, _clean, _decimal


def test_decimales_como_los_lee_django():
    leer = _decimal(8)
    assert leer(112.40000001) == Decimal("112.40000001")
    assert leer(0.1 + 0.2) == Decimal("0.3")  # sin arrastrar el error del número binario
    assert leer(5) == leer(Decimal("5.00000000"))
    assert leer(1e-08) == Decimal("0.00000001")
    assert _decimal(4)(1e-08) == 0


def test_horas_sin_recortar_y_en_utc():
    esperado = datetime(2026, 12, 30, 1, 33, 29, 403734, tzinfo=UTC)
    assert NORMALIZE["timestamptz"]("2026-12-30 01:33:29.403734") == esperado


def test_fila_conserva_vacios_y_acentos():
    reglas = [None, NORMALIZE["bool"], NORMALIZE["jsonb"], NORMALIZE["date"]]
    fila = ("México", 0, '{"b": 1, "a": "ñ"}', None)
    (texto, falso, datos, vacio) = next(_clean([fila], reglas))
    assert (texto, falso, vacio) == ("México", False, None)
    assert json.loads(datos) == {"a": "ñ", "b": 1}


@pytest.mark.django_db
def test_no_escribe_si_el_destino_no_es_postgresql(tmp_path):
    with pytest.raises(CommandError, match="no es PostgreSQL"):
        call_command("sqlite_to_postgres", str(tmp_path / "base.sqlite3"))
