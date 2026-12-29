"""Cada acción frente al S&P 500: el mismo dinero, en las mismas fechas."""

import random
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from django.db.models import F
from rest_framework.test import APIClient

from modules.accounts.models import InvestmentAccount
from modules.instruments.models import Instrument, InstrumentIdentifier
from modules.portfolio.models import Transaction
from modules.portfolio.services import record_buy, record_sell, record_split, reverse_transaction
from modules.pricing.history_models import DailyClose
from modules.pricing.services import record_price
from modules.technical.models import TechnicalClose

from .results import stock_results
from .stock_benchmark import index_gains

T0 = datetime(2026, 1, 5, 18, tzinfo=UTC)
TODAY = date(2026, 2, 4)


@pytest.fixture
def acc(db):
    user = get_user_model().objects.create_user("ana", password="x")
    return InvestmentAccount.objects.create(owner=user, name="GBM", broker="GBM_USA")


@pytest.fixture(autouse=True)
def today(monkeypatch):
    monkeypatch.setattr("modules.portfolio.stock_benchmark.timezone.now", lambda: T0 + timedelta(days=30))


def stock(ticker):
    ins = Instrument.objects.create(asset_class="STOCK", name=ticker, quantity_scale=8, currency="USD")
    InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value=ticker)
    return ins


def fund(closes, model=DailyClose, ticker="VOO", provider="YAHOO_UNOFFICIAL"):
    found = InstrumentIdentifier.objects.filter(kind="TICKER", value=ticker).first()
    ins = found.instrument if found else stock(ticker)
    model.objects.bulk_create(
        model(instrument=ins, date=T0.date() + timedelta(days=d), close=D(999), adj_close=D(str(p)), currency="USD",
              provider=provider) for d, p in closes.items()
    )  # fmt: skip


def buy(acc, ins, n, price, day=0, **kw):
    return record_buy(
        account=acc, instrument=ins, quantity=D(n), price=D(price), executed_at=T0 + timedelta(days=day), **kw
    )


def sell(acc, ins, n, price, day, **kw):
    return record_sell(
        account=acc, instrument=ins, quantity=D(n), price=D(price), executed_at=T0 + timedelta(days=day), **kw
    )


def test_cada_parte_entra_y_sale_del_fondo_en_sus_fechas(acc):
    a = stock("AAA")
    fund({0: 100, 10: 110, 20: 90, 30: 120})
    buy(acc, a, 10, 100)  # 1,000 al fondo a 100
    sell(acc, a, 4, 150, 10)  # sale 400 a 110: +40
    buy(acc, a, 1, 90, 20)  # 90 al fondo a 90
    record_price(a, D(130), "MANUAL", T0 + timedelta(days=30))
    # Quedan 600 (100 → 120: +120) y 90 (90 → 120: +30).
    usd = stock_results(acc.owner)["USD"]
    (row,) = usd["rows"]
    assert row["index"] == "190.00"
    # Tus acciones: 200 en la venta, 180 y 40 sin vender.
    assert row["total"] == "420.00" and row["versus"] == "230.00"
    assert usd["totals"]["versus"] == "230.00"
    assert usd["fund"] == {"ticker": "VOO", "as_of": TODAY, "reason": None, "other_day": []}


def closes(ins, by_day):
    DailyClose.objects.bulk_create(
        DailyClose(instrument=ins, date=T0.date() + timedelta(days=d), close=D(p), adj_close=D(p), currency="USD",
                   provider="T") for d, p in by_day.items()
    )  # fmt: skip


def test_lo_que_se_movio_hoy_no_cuenta_contra_un_fondo_de_ayer(acc):
    a, b, c = stock("AAA"), stock("BBB"), stock("CCC")
    fund({0: 100, 28: 110, 29: 120})  # hoy es el día 30 y el fondo se quedó en el 29
    for ins in (a, b):
        closes(ins, {0: 100, 29: 130})
        buy(acc, ins, 10, 100)
    sell(acc, a, 4, 90, 30)  # hoy se desploma: se vende una parte y el resto vale 90
    buy(acc, c, 1, 100, 30)  # comprada hoy
    for ins, price in ((a, 90), (b, 90), (c, 70)):
        record_price(ins, D(price), "MANUAL", T0 + timedelta(days=30))
    usd = stock_results(acc.owner)["USD"]
    rows = {r["ticker"]: (r["total"], r["compared"], r["index"], r["versus"]) for r in usd["rows"]}
    assert rows["AAA"] == ("-100.00", "300.00", "200.00", "100.00")  # al día 29: +30 % contra +20 %
    assert rows["BBB"] == ("-100.00", "300.00", "200.00", "100.00")
    assert rows["CCC"] == ("-30.00", "0.00", "0.00", "0.00")  # ese día ni la tenías
    assert usd["totals"]["total"] == "-230.00" and usd["totals"]["versus"] == "200.00"


def test_sin_cierre_de_ese_dia_usa_el_ultimo_precio_y_lo_dice(acc):
    a = stock("AAA")
    fund({0: 100, 29: 120})
    buy(acc, a, 10, 100)
    record_price(a, D(130), "MANUAL", T0 + timedelta(days=30))
    usd = stock_results(acc.owner)["USD"]
    assert usd["totals"]["versus"] == "100.00" and usd["fund"]["other_day"] == ["AAA"]
    record_price(a, D(140), "GBM_REPORT", T0 + timedelta(days=30, hours=1))
    closes(a, {29: 125})
    usd = stock_results(acc.owner)["USD"]
    assert usd["totals"]["versus"] == "50.00" and usd["fund"]["other_day"] == []


def test_un_split_de_hoy_y_el_cierre_de_ayer(acc):
    a = stock("AAA")
    fund({0: 100, 29: 100})
    closes(a, {0: 100, 29: 110})
    buy(acc, a, 10, 100)
    record_split(account=acc, instrument=a, ratio=D(2), effective_at=T0 + timedelta(days=30))
    record_price(a, D(60), "YAHOO_UNOFFICIAL", T0 + timedelta(days=30, hours=1))
    (row,) = stock_results(acc.owner)["USD"]["rows"]
    assert (row["total"], row["compared"]) == ("200.00", "100.00")  # 20 × 60 y 20 × 55


def test_sin_cierres_del_fondo_se_dice_y_no_hay_cifra(acc):
    a = stock("AAA")
    fund({10: 100, 30: 120})  # empieza después de la compra
    buy(acc, a, 1, 100)
    record_price(a, D(130), "MANUAL", T0 + timedelta(days=30))
    usd = stock_results(acc.owner)["USD"]
    assert usd["rows"][0]["index"] is None and usd["rows"][0]["versus"] is None
    assert usd["totals"]["versus"] is None and usd["totals"]["total"] == "30.00"
    assert "faltan cierres de VOO" in usd["fund"]["reason"]


def test_un_saldo_de_apertura_no_se_compara_y_deja_sin_total(acc):
    a, b = stock("AAA"), stock("BBB")
    fund({0: 100, 30: 120})
    buy(acc, a, 1, 100)
    buy(acc, b, 1, 100, origin=Transaction.Origin.OPENING)
    for ins in (a, b):
        record_price(ins, D(130), "MANUAL", T0 + timedelta(days=30))
    usd = stock_results(acc.owner)["USD"]
    assert {r["ticker"]: r["versus"] for r in usd["rows"]} == {"AAA": "10.00", "BBB": None}
    assert usd["totals"]["versus"] is None and usd["totals"]["total"] == "60.00"


def test_usa_la_serie_mas_reciente_aunque_sea_mas_corta(acc):
    fund({d: 100 for d in range(-20, 25)})  # más larga, pero se quedó seis días atrás
    fund({0: 100, 30: 150}, model=TechnicalClose)
    a = stock("AAA")
    buy(acc, a, 1, 100)
    found = index_gains(acc.owner)
    assert found["gains"] == {a.id: D(50)} and found["as_of"] == TODAY


def test_lo_revertido_y_los_splits_no_cambian_el_dinero(acc):
    a = stock("AAA")
    fund({0: 100, 10: 110, 30: 120})
    buy(acc, a, 10, 100)
    reverse_transaction(buy(acc, a, 5, 100, 1))
    reverse_transaction(sell(acc, a, 3, 100, 10))
    record_split(account=acc, instrument=a, ratio=D(2), effective_at=T0 + timedelta(days=12))
    assert index_gains(acc.owner)["gains"] == {a.id: D(200)}


def test_si_la_accion_es_el_propio_fondo_no_hay_diferencia(acc):
    """Identidad: comprar y vender el fondo a su cierre ajustado da lo mismo que el fondo, con lotes al azar."""
    rng, prices = random.Random(7), {d: round(100 + 3 * d * random.Random(d).random(), 2) for d in range(31)}
    fund(prices)
    ins = InstrumentIdentifier.objects.get(value="VOO").instrument
    DailyClose.objects.filter(instrument=ins).update(close=F("adj_close"))  # aquí también se tiene el fondo
    held = D(0)
    for day in range(30):
        if rng.random() < 0.6 or not held:
            n = D(str(round(rng.uniform(0.1, 4), 6)))
            buy(acc, ins, n, str(prices[day]), day)
            held += n
        else:
            n = (held * D(str(rng.random()))).quantize(D("0.000001"))
            sell(acc, ins, n, str(prices[day]), day)
            held -= n
    record_price(ins, D(str(prices[30])), "MANUAL", T0 + timedelta(days=30))
    (row,) = stock_results(acc.owner)["USD"]["rows"]
    assert abs(D(row["versus"])) <= D("0.01") and D(row["index"]) != 0


def test_la_ficha_lleva_la_misma_cifra_y_solo_cuenta_lo_propio(acc):
    a = stock("AAA")
    fund({0: 100, 30: 120})
    buy(acc, a, 1, 100)
    record_price(a, D(130), "MANUAL", T0 + timedelta(days=30))
    client = APIClient()
    client.force_authenticate(acc.owner)
    result = client.get("/api/v1/research/sheet?ticker=AAA").json()["result"]
    assert (result["index"], result["versus"], result["fund"]) == ("20.00", "10.00", "VOO")
    other = get_user_model().objects.create_user("otra", password="x")
    assert index_gains(other)["gains"] == {}
