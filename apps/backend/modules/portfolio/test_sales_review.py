from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone

from modules.accounts.models import InvestmentAccount
from modules.instruments.models import Instrument, InstrumentIdentifier
from modules.portfolio.sales_review import sales_review
from modules.portfolio.services import record_buy, record_sell, reverse_transaction
from modules.pricing.history_models import DailyClose

T0 = datetime(2026, 3, 2, 18, tzinfo=UTC)


@pytest.fixture
def account(db):
    user = get_user_model().objects.create_user("ana", password="x")
    return InvestmentAccount.objects.create(owner=user, name="GBM", broker="GBM_USA")


def stock(ticker, sold_close=None, last_close=None, sold=T0 + timedelta(days=10), age=0):
    ins = Instrument.objects.create(asset_class="STOCK", name=ticker, quantity_scale=8)
    InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value=ticker)
    for day, price in ((sold.date(), sold_close), (timezone.localdate() - timedelta(days=age), last_close)):
        if price is not None:
            DailyClose.objects.create(
                instrument=ins, date=day, close=D(price), adj_close=D(price), currency="USD", provider="T"
            )
    return ins


def buy(account, ins, quantity, price, when=T0, **kw):
    return record_buy(
        account=account, instrument=ins, quantity=D(quantity), price=D(price), executed_at=when, **kw
    )


def sell(account, ins, quantity, price, when=T0 + timedelta(days=10), **kw):
    return record_sell(
        account=account, instrument=ins, quantity=D(quantity), price=D(price), executed_at=when, **kw
    )


def test_las_ejecuciones_del_mismo_dia_son_una_venta(account):
    a = stock("AAA", 12, 15)
    buy(account, a, 6, 10)
    buy(account, a, 4, 10, T0 + timedelta(days=5))
    sell(account, a, 6, 12)
    sell(account, a, 4, 12, T0 + timedelta(days=10, hours=1), fees=D(1))
    data = sales_review(account.owner)["USD"]
    (row,) = data["rows"]
    assert (row["quantity"], row["net"], row["result"], row["result_pct"]) == (
        "10",
        "119.00",
        "19.00",
        "19.00",
    )
    assert row["days"] == 8  # 6 títulos por 10 días y 4 por 5
    assert (row["today"], row["after"]) == ("150.00", "31.00")
    s = data["summary"]
    assert (s["count"], s["won_pct"], s["won"]["average_days"], s["lost"]["count"]) == (1, "100.00", 8, 0)
    assert s["lost"]["average"] is None and s["after"]["difference"] == "31.00"


def test_ganadoras_perdedoras_y_lo_que_paso_despues(account):
    a, b, c = stock("AAA", 20, 10), stock("BBB", 5, 8), stock("CCC", 10, 10)
    for ins in (a, b, c):
        buy(account, ins, 1, 10)
    sell(account, a, 1, 20)
    sell(account, b, 1, 5)
    sell(account, c, 1, 10)  # ni gana ni pierde
    s = sales_review(account.owner)["USD"]["summary"]
    assert (s["count"], s["result"], s["won_pct"]) == (3, "5.00", "33.33")
    assert (s["won"]["average_pct"], s["lost"]["average_pct"]) == ("100.00", "-50.00")
    assert (s["after"]["rose"], s["after"]["fell"], s["after"]["difference"]) == (1, 1, "-7.00")


def test_un_split_posterior_a_la_venta_convierte_los_titulos(account):
    a = stock("AAA", 25, 30)  # vendida a 100; el cierre de ese día ya viene dividido 4 a 1
    buy(account, a, 2, 80)
    sell(account, a, 2, 100)
    (row,) = sales_review(account.owner)["USD"]["rows"]
    assert (row["today"], row["after"]) == ("240.00", "40.00")


@pytest.mark.parametrize(
    "closes",
    [(None, 15), (12, None), (7, 15)],
    ids=["sin_cierre_de_ese_dia", "cierre_viejo", "salto_sin_explicar"],
)
def test_sin_cierre_comparable_se_dice_cual_falta(account, closes):
    good, bad = stock("AAA", 12, 15), stock("BBB", *closes)
    for ins in (good, bad):
        buy(account, ins, 1, 10)
        sell(account, ins, 1, 12)
    data = sales_review(account.owner)["USD"]
    after = data["summary"]["after"]
    assert (after["count"], after["difference"], after["missing"]) == (1, "3.00", ["BBB"])
    assert data["summary"]["count"] == 2 and data["summary"]["result"] == "4.00"


def test_lo_estimado_se_marca_y_no_cuenta_dias(account):
    a = stock("AAA", 12, 15)
    buy(account, a, 1, 10, origin="OPENING")
    sell(account, a, 1, 12)
    data = sales_review(account.owner)["USD"]
    assert data["rows"][0]["estimated"] and data["rows"][0]["days"] is None
    assert data["summary"]["estimated"] == 1 and data["summary"]["won"]["average_days"] is None


def test_sin_ventas_revertidas_y_de_otra_persona(account, client):
    a = stock("AAA", 12, 15)
    buy(account, a, 2, 10)
    assert sales_review(account.owner) == {}
    reverse_transaction(sell(account, a, 1, 12))
    assert sales_review(account.owner) == {}
    sell(account, a, 1, 12)
    other = get_user_model().objects.create_user("eva", password="x")
    assert sales_review(other) == {}
    assert client.get("/api/v1/portfolio/sales-review").status_code in (401, 403)
    client.force_login(account.owner)
    body = client.get("/api/v1/portfolio/sales-review").json()
    assert body["by_currency"]["USD"]["rows"][0]["ticker"] == "AAA"
