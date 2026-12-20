from datetime import UTC, datetime
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from modules.accounts.models import InvestmentAccount
from modules.instruments.models import Instrument, InstrumentIdentifier
from modules.portfolio.services import record_buy
from modules.pricing.services import record_price

from .models import InvestmentThesis

WHEN = datetime(2026, 3, 2, 17, tzinfo=UTC)


def instrument(ticker, **extra):
    ins = Instrument.objects.create(asset_class="STOCK", name=f"Ficticia {ticker}", **extra)
    InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value=ticker)
    return ins


def client_for(username):
    user = get_user_model().objects.create_user(username, password="x")
    client = APIClient()
    client.force_authenticate(user)
    return user, client


def test_la_ficha_reune_lo_del_usuario_y_no_lo_ajeno(db):
    ins = instrument("AAA")
    record_price(ins, D(12), "MANUAL", WHEN)
    user, client = client_for("demo")
    _, stranger = client_for("otro")
    account = InvestmentAccount.objects.create(owner=user, name="GBM", broker="GBM_USA")
    record_buy(account=account, instrument=ins, quantity=D(2), price=D(10), executed_at=WHEN)
    InvestmentThesis.objects.create(
        user=user, instrument=ins, title="Mi tesis", thesis="t", risks="r", invalidation="i"
    )

    data = client.get("/api/v1/research/sheet?ticker=aaa").json()
    assert (data["ticker"], D(data["price"]["value"]), data["position"]["source"]) == ("AAA", 12, "libro")
    assert D(data["position"]["held"]["quantity"]) == 2
    assert [m["operation"] for m in data["movements"]] == ["BUY"]
    assert [t["title"] for t in data["theses"]] == ["Mi tesis"]

    foreign = stranger.get("/api/v1/research/sheet?ticker=AAA").json()
    assert (foreign["position"]["held"], foreign["movements"], foreign["theses"]) == (None, [], [])


@pytest.mark.parametrize("ticker", ["", "ZZZ", "OCULTA"])
def test_sin_emisora_visible_responde_404(db, ticker):
    instrument("OCULTA", research_only=True)
    _, client = client_for("demo")
    assert client.get(f"/api/v1/research/sheet?ticker={ticker}").status_code == 404


def test_exige_sesion(db):
    assert APIClient().get("/api/v1/research/sheet?ticker=AAA").status_code in (401, 403)


def test_la_ficha_suma_la_misma_emisora_en_dos_cuentas(db):
    ins = instrument("AAA")
    record_price(ins, D(12), "MANUAL", WHEN)
    user, client = client_for("demo")
    for name, broker, qty, price in (("GBM", "GBM_USA", 2, 10), ("MP", "MERCADO_PAGO", 6, 14)):
        account = InvestmentAccount.objects.create(owner=user, name=name, broker=broker)
        record_buy(account=account, instrument=ins, quantity=D(qty), price=D(price), executed_at=WHEN)

    data = client.get("/api/v1/research/sheet?ticker=AAA").json()
    held = data["position"]["held"]
    assert (D(held["quantity"]), D(held["average_cost"]), D(held["market_value"])) == (8, 13, 96)
    assert (D(held["unrealized_pnl"]), D(held["weight_pct"])) == (-8, 100)
    assert data["movements_total"] == 2
