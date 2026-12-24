"""Impacto de una compra o venta hipotética. Datos ficticios."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient

from modules.accounts.models import InvestmentAccount
from modules.imports.models import PositionSnapshot
from modules.instruments.models import Instrument, InstrumentIdentifier
from modules.portfolio.models import Transaction
from modules.portfolio.services import record_buy
from modules.pricing.history_models import DailyClose
from modules.pricing.services import record_price

from .models import PortfolioPolicy

NOW = datetime.now(UTC)
URL = "/api/v1/portfolio/trade-impact"


def make(ticker, price=100, **kwargs):
    ins = Instrument.objects.create(asset_class=kwargs.pop("asset_class", "STOCK"), name=ticker, **kwargs)
    InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value=ticker)
    if price:
        record_price(ins, D(price), "MANUAL", NOW)
    return ins


@pytest.fixture
def client(db):
    """AAA 600, BBB 300 y 100 de efectivo: 1,000 USD."""
    user = get_user_model().objects.create_user("ana", password="x")
    account = InvestmentAccount.objects.create(owner=user, name="GBM", broker="GBM_USA")
    for ticker, quantity in (("AAA", 6), ("BBB", 3)):
        record_buy(
            account=account, instrument=make(ticker), quantity=D(quantity), price=D(100),
            executed_at=datetime(2026, 1, 1, tzinfo=UTC),
        )  # fmt: skip
    PositionSnapshot.objects.create(account=account, file_sha256="a" * 64, as_of=NOW, cash_amount=D(100))
    api = APIClient()
    api.force_authenticate(user)
    api.user = user
    return api


def post(client, **body):
    return client.post(URL, body, format="json")


def weights(side):
    return [round(float(side[k]), 4) for k in ("position_weight", "cash_weight", "total_usd")]


def test_comprar_con_efectivo_no_cambia_el_total(client):
    d = post(client, ticker="bbb", side="buy", amount="100").json()
    assert weights(d["before"]) == [0.3, 0.1, 1000] and weights(d["after"]) == [0.4, 0.0, 1000]
    assert D(d["shares"]) == 1 and d["price_provider"] == "MANUAL"
    assert not Transaction.objects.filter(quantity=1).exists()


def test_comprar_con_una_aportacion_nueva_aumenta_el_total(client):
    d = post(client, ticker="BBB", side="buy", shares="10", funding="external").json()
    assert weights(d["after"]) == [0.65, 0.05, 2000] and D(d["amount_usd"]) == 1000


def test_vender_pasa_a_efectivo_y_vender_todo_quita_la_posicion(client):
    assert weights(post(client, ticker="AAA", side="sell", amount="200").json()["after"]) == [0.4, 0.3, 1000]
    assert weights(post(client, ticker="AAA", side="sell", shares="6").json()["after"]) == [0, 0.7, 1000]
    retired = post(client, ticker="AAA", side="sell", shares="6", funding="external").json()["after"]
    assert weights(retired) == [0, 0.25, 400]


def test_no_deja_vender_de_mas_ni_gastar_el_efectivo_que_no_hay(client):
    sold = post(client, ticker="BBB", side="sell", amount="300.01")
    assert sold.status_code == 400 and "300.00 USD de BBB" in sold.json()["detail"]
    bought = post(client, ticker="BBB", side="buy", amount="100.01")
    assert bought.status_code == 400 and "no alcanza" in bought.json()["detail"]


def test_una_emisora_que_no_tienes_usa_su_ultimo_cierre_guardado(client):
    new = make("CCC", price=None, asset_class="ETF")
    assert "no tiene un precio" in post(client, ticker="CCC", amount="50").json()["ticker"]
    DailyClose.objects.create(
        instrument=new,
        date=timezone.localdate() - timedelta(days=2),
        close=D(25),
        currency="USD",
        provider="T",
    )
    d = post(client, ticker="CCC", amount="50").json()
    assert D(d["shares"]) == 2 and float(d["price_age_hours"]) > 20
    assert float(d["before"]["class_weight"]) == 0 and float(d["after"]["class_weight"]) == 0.05
    assert "No conozco ZZZ" in post(client, ticker="ZZZ", amount="50").json()["ticker"]


def test_dice_que_limites_de_la_politica_se_incumplirian_y_cuales_se_corrigen(client):
    PortfolioPolicy.objects.create(user=client.user, name="P", max_position_pct=D(50), min_cash_pct=D(5))
    d = post(client, ticker="BBB", side="buy", amount="100").json()
    assert [b["type"] for b in d["new_breaches"]] == ["min_cash"] and d["solved_breaches"] == []
    d = post(client, ticker="AAA", side="sell", amount="200").json()
    assert [b["subject"] for b in d["solved_breaches"]] == ["AAA"] and d["new_breaches"] == []


def test_la_volatilidad_se_mide_en_las_mismas_fechas(client):
    today = timezone.localdate()
    for ticker, size in (("AAA", 1), ("BBB", 10)):
        ins = InstrumentIdentifier.objects.get(value=ticker).instrument
        for n in range(200 if ticker == "AAA" else 90):
            day: date = today - timedelta(days=n)
            DailyClose.objects.create(
                instrument=ins, date=day, close=D(100 + size * (day.toordinal() % 2)), currency="USD", provider="T"
            )  # fmt: skip
    d = post(client, ticker="BBB", side="buy", amount="100").json()
    assert float(d["after"]["volatility"]) > float(d["before"]["volatility"]) > 0
    d = post(client, ticker="BBB", side="sell", shares="3").json()
    assert float(d["after"]["volatility"]) < float(d["before"]["volatility"])


@pytest.mark.parametrize(
    "body",
    [
        {}, {"ticker": "AAA"}, {"ticker": "AAA", "amount": "1", "shares": "1"}, {"ticker": "AAA", "amount": "-1"},
        {"ticker": "AAA", "amount": "NaN"}, {"ticker": "AAA", "amount": "9" * 400}, {"ticker": "AAA", "shares": "1e9"},
        {"ticker": "AAA", "amount": "1", "side": "short"}, {"ticker": "AAA", "amount": "1", "funding": "x"},
        {"ticker": ["AAA"], "amount": {}},
    ],
)  # fmt: skip
def test_entradas_invalidas(client, body):
    assert client.post(URL, body, format="json").status_code == 400


def test_exige_sesion(db):
    assert APIClient().post(URL, {}, format="json").status_code in (401, 403)
