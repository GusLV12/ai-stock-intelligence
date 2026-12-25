"""Ganancia por acción: ejemplos hechos a mano y las identidades que debe cumplir con el resto de la app."""

import random
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from modules.accounts.models import InvestmentAccount
from modules.instruments.models import Instrument, InstrumentIdentifier
from modules.portfolio.models import CashEvent, Transaction
from modules.portfolio.services import (
    record_buy,
    record_cash_event,
    record_sell,
    record_split,
    reverse_cash_event,
    reverse_transaction,
)
from modules.pricing.services import record_price

URL = "/api/v1/portfolio/results"
T0 = datetime(2026, 1, 5, 18, tzinfo=UTC)


@pytest.fixture
def ctx(db):
    user = get_user_model().objects.create_user("ana", password="x")
    client = APIClient()
    client.force_authenticate(user)
    return client, InvestmentAccount.objects.create(owner=user, name="GBM", broker="GBM_USA")


def stock(ticker):
    ins = Instrument.objects.create(asset_class="STOCK", name=f"{ticker} Inc", quantity_scale=8)
    InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value=ticker)
    return ins


def buy(acc, ins, n, price, day=0, **kw):
    return record_buy(
        account=acc, instrument=ins, quantity=D(n), price=D(price), executed_at=T0 + timedelta(days=day), **kw
    )


def sell(acc, ins, n, price, day, **kw):
    return record_sell(
        account=acc, instrument=ins, quantity=D(n), price=D(price), executed_at=T0 + timedelta(days=day), **kw
    )


def cash(acc, ins, kind, amount, day=20):
    return record_cash_event(
        account=acc, instrument=ins, kind=kind, amount=D(amount), occurred_at=T0 + timedelta(days=day)
    )


def get(client):
    return client.get(URL).json()["by_currency"]


def test_ventas_posicion_y_dividendos_con_un_ejemplo_a_mano(ctx):
    client, acc = ctx
    a, b = stock("AAA"), stock("BBB")
    buy(acc, a, 10, 100, fees=D(1))  # cuesta 1001
    sell(acc, a, 4, 120, 5, fees=D(2))  # 480 − 2 − 400.40 = 77.60
    record_price(a, D(90), "MANUAL", T0 + timedelta(days=9))  # 6 × 90 − 600.60 = −60.60
    cash(acc, a, "DIVIDEND", 5)
    cash(acc, a, "WITHHOLDING", "0.50")
    buy(acc, b, 2, 50)
    sell(acc, b, 2, 40, 6)  # vendida entera: −20, y no necesita precio
    usd = get(client)["USD"]
    assert [r["ticker"] for r in usd["rows"]] == ["AAA", "BBB"]
    one, two = usd["rows"]
    assert (one["realized"], one["unrealized"], one["dividends"], one["total"]) == (
        "77.60",
        "-60.60",
        "4.50",
        "21.50",
    )
    assert (one["bought"], one["total_pct"], one["held"], one["estimated"]) == (
        "1001.00",
        "2.15",
        True,
        False,
    )
    assert (two["realized"], two["unrealized"], two["total"], two["total_pct"], two["held"]) == (
        "-20.00", "0.00", "-20.00", "-20.00", False,
    )  # fmt: skip
    assert usd["totals"] == {
        "realized": "57.60", "unrealized": "-60.60", "dividends": "4.50", "total": "1.50", "bought": "1101.00",
        "total_pct": "0.14",
    }  # fmt: skip


def test_sin_precio_no_hay_total_y_se_dice_cual_falta(ctx):
    client, acc = ctx
    a, b = stock("AAA"), stock("BBB")
    buy(acc, a, 1, 100)
    buy(acc, b, 1, 100)
    record_price(a, D(110), "MANUAL", T0)
    usd = get(client)["USD"]
    assert usd["unpriced"] == ["BBB"] and usd["rows"][-1]["total"] is None
    assert usd["totals"]["total"] is None and usd["totals"]["total_pct"] is None
    assert usd["totals"]["realized"] == "0.00"


def test_lo_revertido_no_cuenta_y_lo_estimado_se_marca(ctx):
    client, acc = ctx
    a, b, c = stock("AAA"), stock("BBB"), stock("CCC")
    reverse_transaction(buy(acc, a, 5, 100))
    buy(acc, b, 1, 100, origin="SNAPSHOT")
    record_price(b, D(100), "MANUAL", T0)
    buy(acc, c, 2, 10)
    reverse_transaction(sell(acc, c, 1, 99, 3))
    reverse_cash_event(cash(acc, c, "DIVIDEND", 7))
    record_price(c, D(11), "MANUAL", T0)
    rows = {r["ticker"]: r for r in get(client)["USD"]["rows"]}
    assert set(rows) == {"BBB", "CCC"}
    assert rows["BBB"]["estimated"] is True and rows["CCC"]["estimated"] is False
    assert (rows["CCC"]["realized"], rows["CCC"]["dividends"], rows["CCC"]["total"]) == (
        "0.00",
        "0.00",
        "2.00",
    )


def test_suma_cuentas_y_no_mezcla_monedas_ni_usuarios(ctx):
    client, acc = ctx
    other = InvestmentAccount.objects.create(owner=acc.owner, name="Otra", broker="OTHER")
    stranger = InvestmentAccount.objects.create(
        owner=get_user_model().objects.create_user("eva", password="x"), name="Ajena", broker="GBM_USA"
    )
    a = stock("AAA")
    peso = Instrument.objects.create(asset_class="STOCK", name="PESO", currency="MXN", quantity_scale=8)
    for account in (acc, other, stranger):
        buy(account, a, 1, 100)
    buy(acc, peso, 1, 50)
    record_price(a, D(130), "MANUAL", T0)
    record_price(peso, D(60), "MANUAL", T0)
    data = get(client)
    assert len(data["USD"]["rows"]) == 1 and data["USD"]["totals"]["total"] == "60.00"
    assert data["MXN"]["totals"]["total"] == "10.00"
    assert get(APIClient_for(stranger.owner))["USD"]["totals"]["total"] == "30.00"


def APIClient_for(user):
    client = APIClient()
    client.force_authenticate(user)
    return client


def test_libro_vacio_y_sesion_obligatoria(ctx):
    client, _ = ctx
    assert get(client) == {}
    assert APIClient().get(URL).status_code in (401, 403)


def test_ficha_de_una_emisora_ya_vendida(ctx):
    client, acc = ctx
    a = stock("AAA")
    stock("ZZZ")
    buy(acc, a, 1, 100)
    sell(acc, a, 1, 130, 4)
    sheet = client.get("/api/v1/research/sheet?ticker=AAA").json()
    assert sheet["position"]["held"] is None
    assert sheet["result"]["total"] == "30.00" and sheet["result"]["held"] is False
    assert client.get("/api/v1/research/sheet?ticker=ZZZ").json()["result"] is None


def test_cuadra_con_el_dinero_que_entro_y_salio(ctx):
    """Con operaciones al azar: ganancia = ventas netas + valor de hoy + dividendos − todo lo comprado."""
    client, acc = ctx
    rng = random.Random(20261225)
    for i in range(6):
        ins, held, last = stock(f"T{i}"), D(0), D(100)
        for day in range(25):
            last = (last * D(str(rng.uniform(0.9, 1.12)))).quantize(D("0.0001"))
            if rng.random() < 0.5 or not held:
                n = D(str(round(rng.uniform(0.1, 4), 6)))
                buy(acc, ins, n, last, day, fees=D(str(round(rng.random(), 2))))
                held += n
            elif rng.random() < 0.7:
                n = held if rng.random() < 0.3 else (held * D(str(rng.random()))).quantize(D("0.000001"))
                if n:
                    sell(acc, ins, n, last, day, fees=D(str(round(rng.random(), 2))))
                    held -= n
        if i % 2 and held:
            record_split(account=acc, instrument=ins, ratio=D(2), effective_at=T0 + timedelta(days=30))
            held, last = held * 2, last / 2
        cash(acc, ins, "DIVIDEND", "3.21")
        record_price(ins, last, "MANUAL", T0 + timedelta(days=40))
        flows = CashEvent.objects.get(instrument=ins).amount + held * last
        for t in Transaction.objects.filter(instrument=ins):
            gross = t.quantity * t.price_per_unit
            flows += gross - t.fees if t.operation == "SELL" else -(gross + t.fees)
        row = next(r for r in get(client)["USD"]["rows"] if r["ticker"] == f"T{i}")
        assert abs(D(row["total"]) - flows) <= D("0.01"), ins.name
    usd = get(client)["USD"]["totals"]
    book = client.get("/api/v1/portfolio/dashboard").json()["totals_by_currency"]["USD"]
    assert (usd["realized"], usd["unrealized"]) == (book["realized_pnl"], book["unrealized_pnl"])
