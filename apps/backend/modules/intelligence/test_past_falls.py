"""Caídas pasadas del índice aplicadas a la cartera de hoy. Datos ficticios, sin red."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient

from modules.accounts.models import InvestmentAccount
from modules.instruments.models import Instrument, InstrumentIdentifier
from modules.portfolio.services import record_buy
from modules.pricing.history_models import DailyClose
from modules.pricing.services import record_price

from .past_falls import change_between, find_falls

URL = "/api/v1/portfolio/past-falls"
NOW = datetime.now(UTC)


def bars(*prices, start=date(2024, 1, 1)):
    return [(start + timedelta(days=i), float(p)) for i, p in enumerate(prices)]


def day(n):
    return date(2024, 1, 1) + timedelta(days=n)


def test_una_caida_va_del_maximo_al_minimo_antes_de_recuperarlo():
    got = find_falls(bars(100, 110, 99, 105, 88, 100, 110, 120, 115, 120, 90, 100))
    assert [(f["from"], f["to"], f["recovered"]) for f in got] == [
        (day(9), day(10), None),
        (day(1), day(4), day(6)),
    ]
    assert [f["index"] for f in got] == pytest.approx([-0.25, -0.2])


def test_solo_las_cinco_mas_hondas_y_nada_si_no_hubo():
    prices = []
    for low in (90, 80, 70, 60, 50, 40):
        prices += [100, low]
    got = find_falls(bars(*prices, 100))
    assert len(got) == 5 and min(f["index"] for f in got) == pytest.approx(-0.6)
    assert max(f["index"] for f in got) == pytest.approx(-0.2)  # la de 10 % se queda fuera
    assert find_falls([]) == [] == find_falls(bars(100, 93, 100))


def test_el_cambio_usa_el_ultimo_cierre_hasta_cada_fecha():
    rows = bars(100, 50, 80)
    assert change_between(rows, day(0), day(5)) == pytest.approx(-0.2)
    assert change_between(rows, day(0), day(30)) is None  # sin cierres cercanos
    assert change_between(rows, day(-1), day(1)) is None and change_between([], day(0), day(1)) is None


@pytest.fixture
def world(db):
    user = get_user_model().objects.create_user("caidas", password="x")
    return user, InvestmentAccount.objects.create(owner=user, name="GBM", broker="GBM_USA")


def make(ticker, changes=None, skip=0):
    """`changes`: cambio de cada día hasta hoy, desde 100."""
    ins = Instrument.objects.create(asset_class="STOCK", name=ticker, quantity_scale=8)
    InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value=ticker)
    if changes:
        price, start, rows = 100.0, timezone.localdate() - timedelta(days=len(changes)), []
        for i, change in enumerate([0.0, *changes]):
            price *= 1 + change
            if i >= skip:
                rows.append(DailyClose(instrument=ins, date=start + timedelta(days=i), close=D(str(round(price, 6))), currency="USD", provider="T"))  # fmt: skip
        DailyClose.objects.bulk_create(rows)
    return ins


def hold(account, ins, value):
    record_buy(account=account, instrument=ins, quantity=D(1), price=D(value), executed_at=NOW)
    record_price(ins, D(value), "MANUAL", NOW)


# Diez días planos con vaivén, una caída de 20 % en un día y la recuperación.
MARKET = [0.01, -0.0099] * 40 + [-0.20] + [0.005] * 60


def test_aplica_lo_que_hizo_cada_una_y_estima_la_que_no_cotizaba(world):
    user, account = world
    make("VOO", MARKET)
    hold(account, make("DOBLE", [2 * c for c in MARKET]), 600)
    hold(account, make("NUEVA", MARKET, skip=100), 400)  # sus cierres empiezan después de la caída
    client = APIClient()
    client.force_authenticate(user)
    body = client.get(URL).json()
    assert body["evaluable"] is True and body["index"] == "VOO" and D(body["value_usd"]) == 1000
    (fall,) = body["falls"]
    rows = {r["ticker"]: r for r in fall["positions"]}
    index = float(fall["index"])
    assert index == pytest.approx(-0.2, abs=0.01)
    assert float(rows["DOBLE"]["change"]) == pytest.approx(-0.4, abs=0.02) and not rows["DOBLE"]["estimated"]
    assert rows["NUEVA"]["estimated"] and float(rows["NUEVA"]["change"]) == pytest.approx(index, abs=0.01)
    assert float(fall["estimated_weight"]) == pytest.approx(0.4)
    assert D(fall["change_usd"]) == pytest.approx(sum(D(r["change_usd"]) for r in fall["positions"]))
    assert float(fall["portfolio"]) == pytest.approx(float(fall["change_usd"]) / 1000)
    small, _, big = body["drops"]
    assert float(small["portfolio"]) == pytest.approx(-(0.6 * 2 + 0.4) * 0.1, abs=0.005)
    assert float(big["portfolio"]) == pytest.approx(3 * float(small["portfolio"]), abs=1e-6)


def test_sin_historial_supone_lo_del_indice_y_nadie_pierde_mas_de_todo(world):
    user, account = world
    make("VOO", MARKET)
    hold(account, make("SINH"), 100)
    hold(account, make("CINCO", [max(-0.9, 5 * c) for c in MARKET]), 100)
    client = APIClient()
    client.force_authenticate(user)
    rows = {r["ticker"]: r for r in client.get(URL).json()["drops"][2]["positions"]}
    assert rows["SINH"]["estimated"] and float(rows["SINH"]["change"]) == pytest.approx(-0.3)
    assert float(rows["CINCO"]["change"]) == -1


def test_dice_que_falta_y_pide_sesion(world):
    user, account = world
    client = APIClient()
    assert client.get(URL).status_code in (401, 403)
    client.force_authenticate(user)
    assert client.get(URL).json()["reason"] == "No tienes posiciones con valor."
    hold(account, make("AAA", MARKET), 100)
    body = client.get(URL).json()
    assert body["evaluable"] is False and "VOO" in body["reason"]
