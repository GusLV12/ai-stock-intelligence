import random
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from modules.accounts.models import InvestmentAccount
from modules.instruments.models import Instrument, InstrumentIdentifier
from modules.portfolio.services import record_buy
from modules.pricing.history_models import DailyClose
from modules.pricing.services import record_price

from .price_range import break_even, year_range

TODAY = date(2026, 6, 10)
NOW = datetime(2026, 6, 10, 18, tzinfo=UTC)
OLD = datetime(2026, 1, 5, 18, tzinfo=UTC)


def days(count, last=TODAY):
    return [last - timedelta(days=n) for n in reversed(range(count))]


def series(values, last=TODAY):
    return list(zip(days(len(values), last), map(D, values), strict=True))


def test_coincide_con_un_calculo_a_mano_en_series_al_azar():
    rnd = random.Random(7)
    for _ in range(200):
        closes = series([rnd.randint(900, 1100) for _ in range(rnd.randint(20, 600))])
        price = D(rnd.randint(900, 1100))
        window = [c for d, c in closes if (TODAY - d).days <= 364] + [price]
        found = year_range(closes, price, TODAY)
        assert (found["high"], found["low"]) == (max(window), min(window))
        assert found["from_high_pct"] <= 0 <= found["from_low_pct"]
        assert found["place_pct"] is None or 0 <= found["place_pct"] <= 100
        assert found["complete"] == (len(closes) >= 358)


def test_un_precio_nuevo_puede_ser_el_maximo_y_no_cuenta_lo_posterior_al_precio():
    closes = [*series([100] * 30), (TODAY + timedelta(days=1), D(130))]
    found = year_range(closes, D(110), TODAY)
    assert (found["high"], found["high_date"], found["low"], found["place_pct"]) == (110, TODAY, 100, 100)
    assert year_range(series([100] * 30), D(100), TODAY)["place_pct"] is None  # sin rango no hay lugar


@pytest.mark.parametrize(
    "closes, price, reason",
    [
        (series([100] * 19), 100, "faltan cierres"),
        (series([100] * 30, TODAY - timedelta(days=8)), 100, "atrasados"),
        (series([100] * 30), 50, "split"),
        (series([100] * 30), 140, "split"),
    ],
)
def test_dice_por_que_no_es_evaluable(closes, price, reason):
    found = year_range(closes, D(price), TODAY)
    assert reason in found["reason"] and "high" not in found


def test_vender_al_precio_de_recuperacion_devuelve_el_costo():
    found = break_even(D(100), D(80), D("0.0025"))
    assert abs(found["break_even"] * (1 - D("0.0025")) - 100) < D("1e-20")
    assert found["to_break_even_pct"] > 25  # bajar 20 % pide subir 25 %, y además la comisión


@pytest.fixture
def client(db):
    user = get_user_model().objects.create_user("ana", password="x")
    account = InvestmentAccount.objects.create(owner=user, name="GBM", broker="GBM_USA")
    for ticker, cost, price in (("AAA", 100, 80), ("BBB", 50, 60)):
        ins = Instrument.objects.create(asset_class="STOCK", name=ticker, quantity_scale=8, currency="USD")
        InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value=ticker)
        record_buy(
            account=account, instrument=ins, quantity=D(10), price=D(cost), fees=D(cost) / 40, executed_at=OLD
        )
        record_price(ins, D(price), "MANUAL", NOW)
        if ticker == "AAA":
            DailyClose.objects.bulk_create(
                DailyClose(instrument=ins, date=d, close=c, currency="USD", provider="YAHOO_UNOFFICIAL")
                for d, c in series([70] + [90] * 398 + [82])
            )
    api = APIClient()
    api.force_authenticate(user)
    return api


def test_el_portafolio_y_la_ficha_dan_lo_mismo(client):
    rows = {r["ticker"]: r for r in client.get("/api/v1/portfolio/price-range").json()["rows"]}
    a, b = rows["AAA"], rows["BBB"]
    # El cierre de 70 es de hace más de 52 semanas: no cuenta.
    assert (a["high"], a["low"], a["place_pct"], a["complete"]) == ("90.00", "80.00", "0.00", True)
    assert (a["from_high_pct"], a["average_cost"], a["fee_pct"], a["fee_year"]) == (
        "-11.11",
        "100.25",
        "0.25",
        2026,
    )
    assert (a["break_even"], a["to_break_even_pct"]) == ("100.50", "25.63")
    # Sin cierres no hay rango, pero sí precio de recuperación.
    assert "faltan cierres" in b["reason"] and b["break_even"] == "50.25"
    assert client.get("/api/v1/research/sheet?ticker=AAA").json()["range"] | {"sector": None} == a


def test_cada_posicion_dice_su_sector(client):
    InstrumentIdentifier.objects.filter(value="AAA").update(value="NVDA")
    rows = {r["ticker"]: r["sector"] for r in client.get("/api/v1/portfolio/price-range").json()["rows"]}
    assert rows == {"NVDA": "Semiconductores", "BBB": None}
    # Un fondo de metales lleva el mismo nombre que en Inteligencia.
    InstrumentIdentifier.objects.filter(value="BBB").update(value="GLDM")
    rows = {r["ticker"]: r["sector"] for r in client.get("/api/v1/portfolio/price-range").json()["rows"]}
    assert rows["GLDM"] == "Oro y plata"


def test_la_ficha_de_una_que_no_tienes_solo_da_el_rango(client):
    client.force_authenticate(get_user_model().objects.create_user("otra", password="x"))
    found = client.get("/api/v1/research/sheet?ticker=AAA").json()["range"]
    assert found["high"] == "90.00" and "break_even" not in found
    assert client.get("/api/v1/portfolio/price-range").json() == {"rows": []}
