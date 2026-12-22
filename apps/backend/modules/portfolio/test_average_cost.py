"""Costo promedio actualizado: cifras hechas a mano, sin red."""

import io
from datetime import UTC, date, datetime
from decimal import Decimal as D

import openpyxl
import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from modules.accounts.models import InvestmentAccount
from modules.instruments.models import Instrument, InstrumentIdentifier
from modules.portfolio.average_cost import average_cost_year, fix_day_for, update_factor
from modules.portfolio.services import record_buy, record_sell, record_split
from modules.pricing.models import PriceIndex
from modules.pricing.providers import BanxicoFixProvider, ProviderError
from modules.pricing.services import record_fx

URL = "/api/v1/tax/years/2026/average-cost"


def at(month, day, year=2026):
    return datetime(year, month, day, 18, tzinfo=UTC)


def fix(month, day, rate):
    record_fx("USD", "MXN", D(rate), "BANXICO_FIX", at(month, day))


def inpc(**values):
    for key, value in values.items():
        PriceIndex.objects.create(month=date(2026, int(key[1:]), 1), value=D(value), provider="T")


@pytest.fixture
def world(db):
    user = get_user_model().objects.create_user("promedio")
    accounts = [InvestmentAccount.objects.create(owner=user, name=n, broker="GBM_USA") for n in "AB"]
    ins = Instrument.objects.create(asset_class="STOCK", name="AAA", quantity_scale=8)
    InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value="AAA")
    return user, accounts, ins


def buy(account, ins, quantity, price, when, fees="0"):
    record_buy(
        account=account, instrument=ins, quantity=D(quantity), price=D(price), executed_at=when, fees=D(fees)
    )


def sell(account, ins, quantity, price, when, fees="0"):
    record_sell(
        account=account, instrument=ins, quantity=D(quantity), price=D(price), executed_at=when, fees=D(fees)
    )


def test_el_tipo_de_cambio_es_el_publicado_el_dia_anterior():
    # Miércoles 10 de junio: el DOF del martes 9 trae el FIX del lunes 8.
    assert fix_day_for(date(2026, 6, 10)) == date(2026, 6, 8)
    # Lunes 8: lo último publicado es del viernes 5, con el FIX del jueves 4.
    assert fix_day_for(date(2026, 6, 8)) == date(2026, 6, 4)
    # Jueves 17 de septiembre: el 16 es inhábil; se publicó el 15 con el FIX del 14.
    assert fix_day_for(date(2026, 9, 17)) == date(2026, 9, 14)


def test_el_factor_se_corta_al_diezmilesimo_y_no_baja_de_uno():
    assert update_factor(D("143.588"), D("148.176")) == D("1.0319")  # 1.031952...
    assert update_factor(D("145.831"), D("145.527")) == D(1)


def test_promedia_todas_las_compras_y_las_actualiza(world):
    user, (a, b), ins = world
    buy(a, ins, 2, 100, at(1, 14), fees="5")  # 205 USD
    buy(b, ins, 2, 200, at(3, 11))  # 400 USD, en la otra cuenta
    sell(a, ins, 1, 300, at(6, 10), fees="10")
    fix(1, 12, "20")  # compra 1: 4100 pesos
    fix(3, 9, "18")  # compra 2: 7200 pesos
    fix(6, 8, "17")  # venta: 290 * 17 = 4930 pesos
    inpc(m1="100", m3="102", m5="105")
    out = average_cost_year(user, 2026)
    row = out["rows"][0]
    # Un cuarto de lo comprado: (4100 + 7200) / 4 = 2825
    # Actualizado: (4100 * 1.05 + 7200 * 1.0294) / 4 = (4305 + 7411.68) / 4 = 2929.17
    assert (row["proceeds_mxn"], row["cost_mxn"]) == (D("4930.00"), D("2825.00"))
    assert (row["updated_cost_mxn"], row["result_mxn"]) == (D("2929.17"), D("2000.83"))
    assert out["totals"]["result_mxn"] == D("2000.83") and out["missing_fix"] == [] == out["missing_inpc"]
    assert average_cost_year(user, 2026, b.id)["rows"] == []  # la venta es de la otra cuenta


def test_una_venta_anterior_retira_su_parte_y_al_cerrar_empieza_de_nuevo(world):
    user, (a, _), ins = world
    buy(a, ins, 4, 100, at(1, 14))
    sell(a, ins, 1, 100, at(2, 11))
    buy(a, ins, 3, 200, at(3, 11))
    sell(a, ins, 6, 200, at(6, 10))  # cierra la posición: 3 de 100 y 3 de 200
    buy(a, ins, 1, 50, at(7, 15))
    sell(a, ins, 1, 60, at(8, 12))
    for month, day in ((1, 12), (2, 9), (3, 9), (6, 8), (7, 13), (8, 10)):
        fix(month, day, "10")
    inpc(m1="100", m2="100", m3="100", m5="100", m7="100")
    rows = average_cost_year(user, 2026)["rows"]
    assert [r["cost_mxn"] for r in rows] == [D(1000), D(9000), D(500)]


def test_el_split_solo_multiplica_los_titulos(world):
    user, (a, b), ins = world
    buy(a, ins, 1, 100, at(1, 14))
    buy(b, ins, 2, 50, at(1, 14))
    record_split(account=a, instrument=ins, ratio=D(2), effective_at=at(2, 11))  # A pasa a 2; en total 4
    sell(a, ins, 1, 60, at(6, 10))
    fix(1, 12, "10")
    fix(6, 8, "10")
    inpc(m1="100", m5="100")
    assert average_cost_year(user, 2026)["rows"][0]["cost_mxn"] == D(500)  # 2000 pesos / 4


def test_sin_datos_no_hay_cifra_y_dice_que_falta(world):
    user, (a, _), ins = world
    buy(a, ins, 1, 100, at(1, 14))
    sell(a, ins, 1, 110, at(6, 10))
    fix(6, 8, "17")
    inpc(m5="105")
    out = average_cost_year(user, 2026)
    assert out["rows"][0]["result_mxn"] is None and out["totals"]["result_mxn"] is None
    assert out["missing_fix"] == [date(2026, 1, 12)] and out["missing_inpc"] == [date(2026, 1, 1)]
    assert "tipo de cambio" in out["rows"][0]["reason"] and "INPC" in out["rows"][0]["reason"]
    assert average_cost_year(user, 2025)["rows"] == []


def test_la_api_trae_lo_que_falta_y_no_mezcla_usuarios(world, monkeypatch):
    user, (a, _), ins = world
    buy(a, ins, 1, 100, at(1, 14))
    sell(a, ins, 1, 110, at(6, 10))
    calls = []

    def fake(url, headers=None):
        calls.append(url.split("/series/")[1])
        if "SP1" in url:
            data = [("01/01/2026", "100"), ("01/02/2026", "101"), ("01/05/2026", "105")]
            return {
                "bmx": {"series": [{"idSerie": "SP1", "datos": [{"fecha": f, "dato": d} for f, d in data]}]}
            }
        data = [("12/01/2026", "20"), ("08/06/2026", "17")]
        return {"bmx": {"series": [{"datos": [{"fecha": f, "dato": d} for f, d in data]}]}}

    monkeypatch.setenv("BANXICO_TOKEN", "ficticio")
    monkeypatch.setattr(BanxicoFixProvider.__init__, "__defaults__", (fake,))
    client = APIClient()
    assert client.get(URL).status_code in (401, 403)
    client.force_authenticate(user)
    assert client.get(URL).json()["totals"]["result_mxn"] is None
    body = client.post(URL).json()
    assert body["reason"] is None and body["totals"]["result_mxn"] == "-230.00"  # 1870 - 2000 * 1.05
    assert calls == ["SF43718/datos/2026-01-12/2026-06-08", "SP1/datos/2026-01-01/2026-05-01"]
    client.post(URL)
    assert len(calls) == 2  # ya no falta nada: no vuelve a consultar
    wb = openpyxl.load_workbook(io.BytesIO(client.get("/api/v1/tax/years/2026/export.xlsx").content))
    assert wb["Costo promedio"]["I4"].value == -230
    other = APIClient()
    other.force_authenticate(get_user_model().objects.create_user("ajeno"))
    assert other.get(URL).json()["rows"] == []


@pytest.mark.parametrize("bad", [
    {"idSerie": "OTRA", "datos": []},
    {"idSerie": "SP1", "datos": [{"fecha": "15/01/2026", "dato": "100"}]},
    {"idSerie": "SP1", "datos": [{"fecha": "01/01/2026", "dato": "0"}]},
    {"idSerie": "SP1", "datos": [{"fecha": "01/01/2026"}]},
])  # fmt: skip
def test_un_inpc_inesperado_se_rechaza(bad):
    provider = BanxicoFixProvider("t", http=lambda url, headers=None: {"bmx": {"series": [bad]}})
    with pytest.raises(ProviderError):
        provider.fetch_inpc_range(date(2026, 1, 1), date(2026, 2, 1))
