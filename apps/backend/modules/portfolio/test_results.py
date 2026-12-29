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
        "total_pct": "0.14", "compared": None, "index": None, "versus": None,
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


def money(client):
    return get(client)["USD"]["money"]


def test_dinero_metido_y_su_ganancia(ctx):
    from modules.pricing.services import record_fx

    client, acc = ctx
    a = stock("AAA")
    record_fx("USD", "MXN", D(18), "BANXICO_FIX", T0)
    record_fx("USD", "MXN", D(20), "BANXICO_FIX", T0 + timedelta(days=1))
    cash(acc, None, "DEPOSIT", 1000, 0)
    cash(acc, None, "WITHDRAWAL", 200, 1)
    buy(acc, a, 6, 100, 1)
    cash(acc, a, "DIVIDEND", 5, 2)
    record_price(a, D(110), "MANUAL", T0)
    got = money(client)
    # 200 sin invertir no son una aportación que falte; el dividendo tampoco es dinero que metiste.
    assert (got["deposits"], got["withdrawals"], got["unrecorded"], got["invested"]) == ("1000.00", "200.00", "0.00", "800.00")  # fmt: skip
    assert got["recorded_mxn"] == "14000.00" and got["gain_pct"] == "8.12"  # 65 / 800
    assert got["reason"] is None


def test_lo_que_falta_por_registrar_se_estima_y_se_dice_aparte(ctx):
    client, acc = ctx
    a = stock("AAA")
    buy(acc, a, 1, 100, 0)
    cash(acc, None, "DEPOSIT", 100, 3)  # el broker lo registra días después de la compra: no falta nada
    record_price(a, D(120), "MANUAL", T0)
    assert money(client)["unrecorded"] == "0.00"
    buy(acc, a, 1, 50, 10, origin="SNAPSHOT")  # nadie registró con qué se pagó
    got = money(client)
    assert (got["recorded"], got["unrecorded"], got["invested"]) == ("100.00", "50.00", "150.00")
    assert got["recorded_mxn"] is None  # sin FIX no hay pesos
    cash(acc, None, "DEPOSIT", 50, 12)  # al registrarse deja de estimarse y no se cuenta dos veces
    got = money(client)
    assert (got["recorded"], got["unrecorded"], got["invested"]) == ("150.00", "0.00", "150.00")


def test_sin_depositos_o_con_apertura_lo_metido_no_es_evaluable(ctx):
    client, acc = ctx
    a = stock("AAA")
    buy(acc, a, 1, 100)
    record_price(a, D(120), "MANUAL", T0)
    got = money(client)
    assert got["invested"] is None and got["gain_pct"] is None and "depósitos" in got["reason"]
    cash(acc, None, "DEPOSIT", 100, 0)
    assert money(client)["gain_pct"] == "20.00"
    buy(acc, stock("BBB"), 1, 10, origin="OPENING")
    assert money(client)["invested"] is None and "apertura" in money(client)["reason"]


def test_lo_metido_no_mezcla_cuentas_y_no_da_porcentaje_si_ya_retiraste_mas(ctx):
    client, acc = ctx
    other = InvestmentAccount.objects.create(owner=acc.owner, name="Otra", broker="OTHER")
    a = stock("AAA")
    record_price(a, D(300), "MANUAL", T0)
    cash(acc, None, "DEPOSIT", 500, 0)  # sin invertir: no paga lo que falta en la otra cuenta
    cash(other, None, "DEPOSIT", 40, 0)
    buy(other, a, 1, 100, 1)
    assert (money(client)["unrecorded"], money(client)["invested"]) == ("60.00", "600.00")
    sell(other, a, 1, 900, 2)
    cash(other, None, "WITHDRAWAL", 900, 3)
    got = money(client)
    assert got["invested"] == "-300.00" and got["gain_pct"] is None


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
    # Lo metido más lo ganado es lo que hay: posiciones y efectivo sin invertir.
    cash(acc, None, "DEPOSIT", 2000, 0)
    got = money(client)
    idle = sum((e.signed_amount for e in CashEvent.objects.all()), D(got["unrecorded"]))
    for t in Transaction.objects.all():
        gross = t.quantity * t.price_per_unit
        idle += gross - t.fees if t.operation == "SELL" else -(gross + t.fees)
    assert idle >= D("-0.01")
    assert abs(D(got["invested"]) + D(usd["total"]) - D(book["market_value"]) - idle) <= D("0.02")
