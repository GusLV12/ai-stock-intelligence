"""Rendimiento en pesos y después de inflación: datos ficticios, con el resultado calculado a mano."""

from datetime import UTC, date, datetime
from decimal import Decimal as D

import pytest
from rest_framework.test import APIClient

from modules.portfolio.history import value_history
from modules.portfolio.services import record_buy
from modules.portfolio.test_history import at, closes, world  # noqa: F401  (fixture)
from modules.pricing.models import FxRate, PriceIndex
from modules.pricing.providers import BanxicoFixProvider

URL = "/api/v1/portfolio/history"


def fix(month, day, rate):
    FxRate.objects.create(
        base="USD", quote="MXN", provider="BANXICO_FIX", rate=D(rate), observed_at=datetime(2026, month, day, 18, tzinfo=UTC)
    )  # fmt: skip


def inpc(**months):
    for name, value in months.items():
        PriceIndex.objects.create(month=date(2026, int(name[1:]), 1), value=D(value), provider="T")


@pytest.fixture
def two_buys(world):  # noqa: F811
    """100 USD el 1 de junio y 100 el 1 de julio; terminan en 220: 20 USD de ganancia."""
    user, account, ins = world
    record_buy(account=account, instrument=ins, quantity=D(1), price=D(100), executed_at=at(6, 1))
    record_buy(account=account, instrument=ins, quantity=D(1), price=D(100), executed_at=at(7, 1))
    closes(ins, ((6, 1), 100), ((7, 1), 110))
    return user


def block(user):
    return value_history(user)["documented"]["mxn"]


def test_separa_las_acciones_el_tipo_de_cambio_y_la_inflacion(two_buys):
    fix(6, 1, 20), fix(7, 1, 18)
    inpc(m6=100, m7=110)
    m = block(two_buys)
    # −100×20 −100×18 +220×18 = 160. Las acciones ganaron 20 USD × 18 = 360; el tipo de cambio quitó 200.
    assert (m["gain"], m["fx_effect"]) == ("160.00", "-200.00")
    # Los 2000 de junio valen 2200 en pesos de julio: −2200 −1800 +3960 = −40.
    assert (m["real_gain"], m["inflation_pct"]) == ("-40.00", "10.00")
    assert m["missing_fix"] == [] and m["missing_inpc"] == []


def test_un_dia_sin_fix_usa_el_ultimo_anterior_pero_no_uno_viejo(two_buys):
    fix(5, 29, 20), fix(6, 26, 18)
    assert block(two_buys)["gain"] == "160.00"
    FxRate.objects.all().delete()
    fix(5, 29, 20), fix(6, 20, 18)
    m = block(two_buys)
    assert m["missing_fix"] == [date(2026, 7, 1)] and m["gain"] is None and m["real_gain"] is None


def test_otro_proveedor_no_sustituye_al_fix(two_buys):
    fix(6, 1, 20), fix(7, 1, 18)
    FxRate.objects.filter(rate=18).update(provider="YAHOO_UNOFFICIAL")
    assert block(two_buys)["missing_fix"] == [date(2026, 7, 1)]


def test_sin_inpc_hay_pesos_pero_no_cifra_real(two_buys):
    fix(6, 1, 20), fix(7, 1, 18)
    inpc(m6=100)
    m = block(two_buys)
    assert m["gain"] == "160.00" and m["real_gain"] is None and m["inflation_pct"] is None
    assert m["missing_inpc"] == [date(2026, 7, 1)]


def test_la_api_trae_lo_que_falta_y_solo_envia_fechas(two_buys, monkeypatch):
    calls = []

    def fake(url, headers=None):
        calls.append(url.split("/series/")[1])
        inpc_url = "SP1" in url
        data = (
            [("01/06/2026", "100"), ("01/07/2026", "110")]
            if inpc_url
            else [("01/06/2026", "20"), ("01/07/2026", "18")]
        )
        return {"bmx": {"series": [{"idSerie": "SP1", "datos": [{"fecha": f, "dato": d} for f, d in data]}]}}  # fmt: skip

    monkeypatch.setattr(BanxicoFixProvider.__init__, "__defaults__", (fake,))
    assert APIClient().post(URL).status_code in (401, 403)
    client = APIClient()
    client.force_authenticate(two_buys)
    monkeypatch.delenv("BANXICO_TOKEN", raising=False)
    assert "BANXICO_TOKEN" in client.post(URL).json()["fetch_reason"] and not calls
    monkeypatch.setenv("BANXICO_TOKEN", "ficticio")
    body = client.post(URL).json()
    assert body["fetch_reason"] is None and body["documented"]["mxn"]["real_gain"] == "-40.00"
    assert calls == ["SF43718/datos/2026-05-25/2026-07-01", "SP1/datos/2026-06-01/2026-07-01"]
    client.post(URL)
    assert len(calls) == 2
