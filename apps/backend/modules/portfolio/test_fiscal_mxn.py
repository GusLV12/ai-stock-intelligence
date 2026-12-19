"""Equivalente en pesos de ventas y dividendos: datos ficticios, sin red."""

from datetime import UTC, date, datetime
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from modules.accounts.models import InvestmentAccount
from modules.instruments.models import Instrument, InstrumentIdentifier
from modules.portfolio.fiscal import needed_fix_dates, sales_for_year, year_summary
from modules.portfolio.models import CashEvent
from modules.portfolio.services import record_buy, record_sell
from modules.pricing.providers import BanxicoFixProvider
from modules.pricing.services import record_fx


def at(month, day):
    return datetime(2026, month, day, 18, tzinfo=UTC)


def fix(month, day, rate):
    record_fx("USD", "MXN", D(rate), "BANXICO_FIX", at(month, day))


@pytest.fixture
def world(db):
    user = get_user_model().objects.create_user("pesos")
    account = InvestmentAccount.objects.create(owner=user, name="GBM", broker="GBM_USA")
    ins = Instrument.objects.create(asset_class="STOCK", name="AAA", quantity_scale=8)
    InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value="AAA")
    record_buy(account=account, instrument=ins, quantity=D(2), price=D(100), executed_at=at(3, 2))
    record_sell(account=account, instrument=ins, quantity=D(1), price=D(110), executed_at=at(6, 6))
    CashEvent.objects.create(
        account=account, instrument=ins, kind="DIVIDEND", amount=D(5), currency="USD", occurred_at=at(7, 1)
    )
    return user


def test_cada_operacion_usa_el_tipo_de_cambio_de_su_fecha(world):
    fix(3, 2, "20")
    fix(6, 5, "17")  # la venta es sábado: vale el último FIX anterior
    fix(7, 1, "18")
    sale = sales_for_year(world, 2026)[0]
    # En dólares hubo ganancia; en pesos, pérdida porque el peso se apreció.
    assert (sale["net_proceeds_mxn"], sale["cost_mxn"], sale["result_mxn"]) == (D(1870), D(2000), D(-130))
    assert sale["realized_pnl_book"] == D(10) and "tipo de cambio a MXN" not in sale["pending"]
    mxn = year_summary(world, 2026)["mxn"]
    assert (D(mxn["result"]), D(mxn["dividends"]), mxn["missing_rates"]) == (D(-130), D(90), 0)


def test_sin_tipo_de_cambio_no_hay_total(world):
    fix(6, 5, "17")
    assert sales_for_year(world, 2026)[0]["result_mxn"] is None
    assert needed_fix_dates(world, 2026) == [date(2026, 3, 2), date(2026, 7, 1)]
    mxn = year_summary(world, 2026)["mxn"]
    assert mxn["result"] is None and mxn["dividends"] is None and mxn["missing_rates"] == 2


def test_un_dia_habil_sin_fix_no_usa_el_anterior(world):
    fix(3, 2, "20")
    fix(6, 3, "17")  # miércoles; la venta es sábado y faltan jueves y viernes
    fix(7, 1, "18")
    assert sales_for_year(world, 2026)[0]["result_mxn"] is None
    assert date(2026, 6, 6) in needed_fix_dates(world, 2026)


def test_el_boton_guarda_los_fix_que_faltan(world, monkeypatch):
    def fake(url, headers=None):
        assert url.endswith("/datos/2026-02-23/2026-07-01")
        rows = [("02/03/2026", "20"), ("05/06/2026", "17"), ("01/07/2026", "18"), ("02/07/2026", "N/E")]
        return {"bmx": {"series": [{"datos": [{"fecha": f, "dato": d} for f, d in rows]}]}}

    monkeypatch.setenv("BANXICO_TOKEN", "ficticio")
    monkeypatch.setattr(BanxicoFixProvider.__init__, "__defaults__", (fake,))
    client = APIClient()
    assert client.post("/api/v1/tax/years/2026/fx").status_code in (401, 403)
    client.force_authenticate(world)
    assert client.post("/api/v1/tax/years/2026/fx").json() == {"saved": 3, "missing": 0, "reason": None}
    body = client.get("/api/v1/tax/years/2026/export").content.decode("utf-8-sig")
    assert "Resultado MXN" in body and "-130.00" in body
