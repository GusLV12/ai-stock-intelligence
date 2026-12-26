"""Antes de cerrar el año: cifras hechas a mano, sin red."""

from datetime import UTC, date, datetime
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from modules.accounts.models import InvestmentAccount
from modules.instruments.models import Instrument, InstrumentIdentifier
from modules.portfolio.average_cost import average_cost_year
from modules.portfolio.models import Transaction
from modules.portfolio.services import record_buy, record_sell, record_split
from modules.portfolio.year_end import year_end
from modules.pricing.models import PriceIndex
from modules.pricing.services import record_fx, record_price

TODAY = date(2026, 6, 10)


def at(month, day):
    return datetime(2026, month, day, 18, tzinfo=UTC)


@pytest.fixture
def account(db):
    user = get_user_model().objects.create_user("cierre")
    # Compras del 14 de enero y ventas del 10 de junio; el dólar de hoy es otro.
    for month, day, rate in ((1, 12, "20"), (6, 8, "18")):
        record_fx("USD", "MXN", D(rate), "BANXICO_FIX", at(month, day))
    record_fx("USD", "MXN", D(19), "YAHOO_UNOFFICIAL", at(6, 9))
    for month, value in ((1, "100"), (5, "105")):
        PriceIndex.objects.create(month=date(2026, month, 1), value=D(value), provider="T")
    return InvestmentAccount.objects.create(owner=user, name="GBM", broker="GBM_USA")


def stock(ticker, price=None, asset_class="STOCK"):
    ins = Instrument.objects.create(asset_class=asset_class, name=ticker, quantity_scale=8)
    InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value=ticker)
    if price is not None:
        record_price(ins, D(price), "T", at(6, 9))
    return ins


def buy(account, ins, quantity, price, when=None, **kw):
    record_buy(
        account=account, instrument=ins, quantity=D(quantity), price=D(price), executed_at=when or at(1, 14), **kw
    )  # fmt: skip


def sell(account, ins, quantity, price):
    record_sell(account=account, instrument=ins, quantity=D(quantity), price=D(price), executed_at=at(6, 10))


def test_vender_hoy_usa_costo_actualizado_y_dolar_de_hoy(account):
    win, lose = stock("WIN", 200), stock("LOSE", 80)
    buy(account, win, 2, 100)
    sell(account, win, 1, 200)
    buy(account, lose, 1, 100)
    out = year_end(account.owner, TODAY)
    # Venta: 200 * 18 - 2000 * 1.05 = 1500. Hoy: LOSE 80 * 19 - 2100 = -580; WIN 200 * 19 - 2100 = 1700.
    assert out["sold"]["shares_mxn"] == D("1500.00")
    assert [(r["ticker"], r["result_mxn"]) for r in out["rows"]] == [
        ("LOSE", D("-580.00")),
        ("WIN", D("1700.00")),
    ]
    assert (out["losing"]["count"], out["losing"]["losses_mxn"], out["losing"]["after_mxn"]) == (1, D("-580.00"), D("920.00"))  # fmt: skip
    assert out["fx"]["rate"] == D(19) and out["missing_inpc"] == [] == out["missing_fix"]


def test_si_se_vendiera_de_verdad_al_mismo_precio_y_dolar_el_resultado_es_el_mismo(account):
    ins = stock("AAA", 90)
    buy(account, ins, 3, 100)
    record_split(account=account, instrument=ins, ratio=D(2), effective_at=at(2, 11))
    record_fx("USD", "MXN", D(18), "T", at(6, 10))
    (row,) = year_end(account.owner, TODAY)["rows"]
    sell(account, ins, 6, 90)
    (sold,) = average_cost_year(account.owner, 2026)["rows"]
    assert row["result_mxn"] == sold["result_mxn"] == D("3420.00")  # 6 * 90 * 18 - 6000 * 1.05


def test_los_fondos_van_aparte(account):
    fund, share = stock("ORO", 50, "ETF"), stock("AAA", 100, "ADR")
    buy(account, fund, 2, 100)
    sell(account, fund, 1, 200)
    buy(account, share, 1, 100)
    out = year_end(account.owner, TODAY)
    assert (out["sold"]["shares_mxn"], out["sold"]["funds_mxn"]) == (D(0), D("1500.00"))
    assert (out["losing"]["count"], out["losing"]["losses_mxn"]) == (1, D("-200.00"))  # solo AAA: 1900 - 2100


def test_lo_comprado_este_mes_no_se_actualiza_y_lo_estimado_se_marca(account):
    ins = stock("AAA", 90)
    buy(account, ins, 1, 100, at(6, 10), origin=Transaction.Origin.SNAPSHOT)
    out = year_end(account.owner, TODAY)
    assert (out["rows"][0]["updated_cost_mxn"], out["rows"][0]["result_mxn"]) == (D("1800.00"), D("-90.00"))
    assert out["losing"]["estimated"] == ["AAA"] and out["missing_inpc"] == []


@pytest.mark.parametrize("missing", ["price", "fx", "inpc", "fix"])
def test_sin_un_dato_no_hay_total(account, missing):
    known, other = stock("AAA", 80), stock("BBB", None if missing == "price" else 80)
    if missing in ("inpc", "fix"):  # marzo: sin INPC ni FIX guardados
        record_fx("USD", "MXN", D(20), "BANXICO_FIX", at(3, 9)) if missing == "inpc" else None
        PriceIndex.objects.create(
            month=date(2026, 3, 1), value=D(101), provider="T"
        ) if missing == "fix" else None
    buy(account, known, 1, 100)
    buy(account, other, 1, 100, at(3, 11) if missing in ("inpc", "fix") else None)
    if missing == "fx":
        from modules.pricing.models import FxRate

        FxRate.objects.all().delete()
    out = year_end(account.owner, TODAY)
    row = next(r for r in out["rows"] if r["ticker"] == "BBB")
    assert row["result_mxn"] is None and row["reason"]
    assert (out["losing"]["count"], out["losing"]["losses_mxn"], out["losing"]["after_mxn"]) == (
        None,
        None,
        None,
    )
    if missing == "inpc":
        assert out["missing_inpc"] == [date(2026, 3, 1)]


def test_api_con_sesion_y_solo_lo_propio(account, monkeypatch):
    url = "/api/v1/tax/year-end"
    buy(account, stock("AAA", 80), 1, 100)
    client = APIClient()
    assert client.get(url).status_code in (401, 403)
    client.force_authenticate(account.owner)
    assert [r["ticker"] for r in client.get(url).json()["rows"]] == ["AAA"]
    monkeypatch.delenv("BANXICO_TOKEN", raising=False)
    assert client.post(url).status_code == 200
    client.force_authenticate(get_user_model().objects.create_user("ajeno"))
    body = client.get(url).json()
    assert body["rows"] == [] and body["sold"]["shares_mxn"] == "0" and body["losing"]["losses_mxn"] == "0"
