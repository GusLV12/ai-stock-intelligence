import io
from datetime import UTC, datetime
from decimal import Decimal as D

import openpyxl
import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from modules.accounts.models import InvestmentAccount
from modules.instruments.models import Instrument, InstrumentIdentifier
from modules.pricing.services import record_fx

from .services import record_buy, record_sell

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@pytest.fixture
def client(db):
    user = get_user_model().objects.create_user("demo", password="x")
    account = InvestmentAccount.objects.create(owner=user, name="=2+2", broker="GBM_USA")
    instrument = Instrument.objects.create(name="Empresa Ficticia")
    InstrumentIdentifier.objects.create(instrument=instrument, kind="TICKER", value="AAA")
    common = {"account": account, "instrument": instrument}
    bought, sold = datetime(2026, 3, 3, 17, tzinfo=UTC), datetime(2026, 6, 2, 17, tzinfo=UTC)
    record_buy(**common, quantity=D(2), price=D(100), executed_at=bought)
    record_sell(**common, quantity=D(1), price=D(130), executed_at=sold, fees=D(1))
    client = APIClient()
    client.force_authenticate(user)
    return client


def load(client, year=2026):
    response = client.get(f"/api/v1/tax/years/{year}/export.xlsx")
    assert response.status_code == 200
    assert response["Content-Type"] == XLSX
    assert response["Content-Disposition"] == f'attachment; filename="ventas-{year}.xlsx"'
    return openpyxl.load_workbook(io.BytesIO(response.content))


def rows(sheet):
    return [[c.value for c in row] for row in sheet.iter_rows()]


def test_el_libro_lleva_las_ventas_como_numeros_y_el_texto_no_es_formula(client):
    record_fx("USD", "MXN", D(18), "BANXICO_FIX", datetime(2026, 3, 3, 18, tzinfo=UTC))
    record_fx("USD", "MXN", D(20), "BANXICO_FIX", datetime(2026, 6, 2, 18, tzinfo=UTC))
    wb = load(client)
    header, sale = rows(wb["Ventas"])
    row = dict(zip(header, sale, strict=True))
    assert row["Símbolo"] == "AAA"
    assert row["Ingreso bruto"] == 130
    assert row["Resultado contable"] == 29  # 130 - 1 de comisión - 100 de costo
    assert row["Resultado MXN (referencia)"] == 780  # 129 x 20 - 100 x 18
    account = wb["Ventas"]["B2"]
    assert (account.value, account.data_type) == ("=2+2", "s")
    summary = {r[0]: r[1] for r in rows(wb["Resumen"])}
    assert summary["Resultado en pesos"] == 780


def test_sin_tipo_de_cambio_no_inventa_el_total_en_pesos(client):
    summary = {r[0]: r[1] for r in rows(load(client)["Resumen"])}
    assert summary["Resultado en pesos"] == "No disponible"
    assert summary["Operaciones sin tipo de cambio"] == 1


def test_ejercicio_sin_ventas(client):
    assert len(rows(load(client, 2025)["Ventas"])) == 1
