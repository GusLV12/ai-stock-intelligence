"""Repartir una aportación entre lo que ya se tiene. Datos ficticios."""

import random
from datetime import UTC, datetime
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from modules.accounts.models import InvestmentAccount
from modules.imports.models import PositionSnapshot
from modules.instruments.models import Instrument, InstrumentIdentifier
from modules.portfolio.models import Transaction
from modules.portfolio.services import record_buy
from modules.pricing.services import record_fx, record_price

from .contribution import split
from .models import PortfolioPolicy

NOW = datetime.now(UTC)
URL = "/api/v1/portfolio/contribution-preview"


def make(ticker, price=100, **kwargs):
    ins = Instrument.objects.create(asset_class="STOCK", name=ticker, **kwargs)
    InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value=ticker)
    if price:
        record_price(ins, D(price), "MANUAL", NOW)
    return ins


def buy(account, instrument, quantity):
    record_buy(
        account=account, instrument=instrument, quantity=D(quantity), price=D(100),
        executed_at=datetime(2026, 1, 5, tzinfo=UTC),
    )  # fmt: skip


@pytest.fixture
def client(db):
    """AAA 600, BBB 300 y CCC 100, sin efectivo."""
    user = get_user_model().objects.create_user("ana", password="x")
    account = InvestmentAccount.objects.create(owner=user, name="GBM", broker="GBM_USA")
    for ticker, quantity in (("AAA", 6), ("BBB", 3), ("CCC", 1)):
        buy(account, make(ticker), quantity)
    api = APIClient()
    api.force_authenticate(user)
    api.user, api.account = user, account
    return api


def ask(client, mode="current", amount="200", currency="USD", **extra):
    return client.post(URL, {"amount": amount, "currency": currency, "mode": mode, **extra}, format="json")


def amounts(res):
    assert res.status_code == 200, res.content
    return {r["ticker"]: D(r["amount_usd"]) for r in res.json()["rows"]}


def test_los_tres_repartos(client):
    before = Transaction.objects.count()
    current = ask(client)
    assert amounts(current) == {"AAA": D(120), "BBB": D(60), "CCC": D(20)}
    assert all(r["weight_before_pct"] == r["weight_after_pct"] for r in current.json()["rows"])
    assert amounts(ask(client, "equal", "300")) == {"AAA": D(100), "BBB": D(100), "CCC": D(100)}
    # CCC sube a 300 con los primeros 200; con 100 más suben juntas a 350.
    assert amounts(ask(client, "smallest", "200")) == {"CCC": D(200)}
    level = ask(client, "smallest", "300")
    assert amounts(level) == {"CCC": D(250), "BBB": D(50)} and level.json()["untouched"] == 1
    assert Transaction.objects.count() == before  # nada se registra


def test_repartos_al_azar_suman_y_emparejan():
    rng = random.Random(7)
    for _ in range(300):
        values = {f"T{i}": D(rng.randint(1, 5000)) for i in range(rng.randint(1, 12))}
        money = D(rng.randint(1, 20000))
        for mode in ("current", "equal", "smallest"):
            parts = split(values, money, mode)
            assert abs(sum(parts.values()) - money) < D("1e-15") and min(parts.values()) >= 0
        after = {t: v + parts[t] for t, v in values.items()}
        filled = [after[t] for t in values if parts[t] > 0]
        assert max(filled) - min(filled) < D("1e-15")  # las que reciben quedan iguales
        assert all(after[t] >= max(filled) - D("1e-15") for t in values)  # y ninguna otra queda debajo


def test_pesos_comision_y_redondeo_no_pasan_de_lo_aportado(client):
    assert ask(client, currency="MXN").status_code == 400  # sin tipo de cambio no se inventa
    record_fx("USD", "MXN", D(20), "MANUAL", NOW)
    Transaction.objects.update(fees=D("0.25"))
    data = ask(client, amount="1000.01", currency="MXN").json()
    spent = D(data["invested_usd"]) + D(data["fees_usd"])
    assert D(data["amount_usd"]) == D("50.000500") and data["fee_year"] == 2026
    assert D(data["fees_usd"]) > 0 and 0 <= D(data["left_usd"]) < D("0.01") and spent <= D("50.0005")


def test_solo_algunas_y_lo_que_no_se_puede_repartir(client):
    assert set(amounts(ask(client, "equal", tickers=["aaa", "CCC"]))) == {"AAA", "CCC"}
    assert "No tienes: ZZZ" in str(ask(client, tickers=["ZZZ"]).json())
    buy(client.account, make("SIN", price=None), 1)
    assert ask(client).json()["excluded"] == ["SIN"]
    assert "Sin un precio" in str(ask(client, tickers=["SIN"]).json())
    # El efectivo que ya hay no se toca, pero cuenta en los pesos.
    PositionSnapshot.objects.create(
        account=client.account, file_sha256="a" * 64, as_of=NOW, cash_amount=D(1000)
    )
    data = ask(client).json()
    assert D(data["invested_usd"]) == 200 and D(data["rows"][0]["weight_before_pct"]) == 30


def test_titulos_enteros_y_aportacion_que_no_alcanza(db, client):
    Instrument.objects.update(quantity_scale=0)
    data = ask(client, "equal", "350").json()
    assert D(data["left_usd"]) == 50 and all(D(r["shares"]) == 1 for r in data["rows"])
    assert "no alcanza" in str(ask(client, amount="50").json())


def test_avisa_si_se_pasaria_un_limite_de_la_politica(client):
    PortfolioPolicy.objects.create(user=client.user, name="P", max_position_pct=D(61))
    assert ask(client).json()["new_breaches"] == []
    breaches = ask(client, tickers=["AAA"]).json()["new_breaches"]
    assert [(b["type"], b["subject"]) for b in breaches] == [("position", "AAA")]


@pytest.mark.parametrize(
    "bad",
    [{"amount": "0"}, {"amount": "-1"}, {"amount": "NaN"}, {"amount": "x"}, {"currency": "EUR"}, {"mode": "z"}, {"tickers": "AAA"}],
)  # fmt: skip
def test_entradas_invalidas(client, bad):
    assert (
        client.post(
            URL, {"amount": "10", "currency": "USD", "mode": "equal", **bad}, format="json"
        ).status_code
        == 400
    )


def test_es_de_cada_usuario_y_exige_sesion(client):
    other = APIClient()
    assert ask(other).status_code in (401, 403)
    other.force_authenticate(get_user_model().objects.create_user("beto", password="x"))
    assert ask(other).status_code == 400
