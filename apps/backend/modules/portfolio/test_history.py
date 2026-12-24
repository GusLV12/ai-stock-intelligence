"""Evolución del valor: datos ficticios."""

from datetime import UTC, datetime
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from modules.accounts.models import InvestmentAccount
from modules.instruments.models import Instrument, InstrumentIdentifier
from modules.portfolio.history import value_history
from modules.portfolio.models import CashEvent
from modules.portfolio.services import record_buy, record_sell
from modules.pricing.history_models import DailyClose


def at(month, day):
    return datetime(2026, month, day, 18, tzinfo=UTC)


@pytest.fixture
def world(db):
    user = get_user_model().objects.create_user("evolucion")
    account = InvestmentAccount.objects.create(owner=user, name="GBM", broker="GBM_USA")
    ins = Instrument.objects.create(asset_class="STOCK", name="AAA", quantity_scale=8)
    InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value="AAA")
    return user, account, ins


def closes(ins, *rows):
    for day, price in rows:
        DailyClose.objects.create(
            instrument=ins, date=at(*day).date(), close=D(price), currency="USD", provider="T"
        )


def test_el_rendimiento_no_cuenta_las_aportaciones_como_ganancia(world):
    user, account, ins = world
    record_buy(account=account, instrument=ins, quantity=D(1), price=D(100), executed_at=at(6, 1))
    record_buy(account=account, instrument=ins, quantity=D(1), price=D(100), executed_at=at(7, 1))
    CashEvent.objects.create(
        account=account, instrument=ins, kind="DIVIDEND", amount=D(2), currency="USD", occurred_at=at(7, 10)
    )
    closes(ins, ((6, 1), 100), ((7, 1), 100), ((7, 6), 100), ((7, 10), 110))
    doc = value_history(user)["documented"]
    assert [p["value"] for p in doc["points"]][-1] == "220.00" and doc["points"][-1]["invested"] == "200.00"
    assert (doc["bought"], doc["income"], doc["gain"], doc["twr_pct"]) == ("100.00", "2.00", "22.00", "11.00")
    assert float(doc["money_pct"]) > 0 and doc["annualized"] is False


def test_el_periodo_empieza_en_la_apertura_aunque_haya_compras_reales_anteriores(world):
    user, account, ins = world
    other = Instrument.objects.create(asset_class="STOCK", name="BBB", quantity_scale=8)
    InstrumentIdentifier.objects.create(instrument=other, kind="TICKER", value="BBB")
    record_buy(account=account, instrument=other, quantity=D(1), price=D(40), executed_at=at(3, 2))
    record_buy(
        account=account, instrument=ins, quantity=D(1), price=D(90), executed_at=at(6, 1), origin="OPENING"
    )
    record_buy(account=account, instrument=ins, quantity=D(1), price=D(100), executed_at=at(7, 1))
    closes(ins, ((6, 1), 100), ((7, 1), 100))
    closes(other, ((6, 1), 50), ((7, 1), 60))
    doc = value_history(user)["documented"]
    assert doc["from"] == at(6, 1).date()
    assert (doc["start_value"], doc["end_value"], doc["bought"], doc["gain"]) == (
        "150.00", "260.00", "100.00", "10.00",
    )  # fmt: skip


def test_una_apertura_sin_operaciones_posteriores_no_es_evaluable(world):
    user, account, ins = world
    record_buy(account=account, instrument=ins, quantity=D(1), price=D(90), executed_at=at(5, 1))
    record_buy(
        account=account, instrument=ins, quantity=D(1), price=D(90), executed_at=at(6, 1), origin="OPENING"
    )
    assert "después del saldo de apertura" in value_history(user)["documented"]["reason"]


def test_sin_cierre_no_se_inventa_el_valor(world):
    user, account, ins = world
    record_buy(account=account, instrument=ins, quantity=D(1), price=D(100), executed_at=at(6, 1))
    assert "Faltan cierres de AAA" in value_history(user)["documented"]["reason"]


def sold_before_split(world, buy, sell):
    """BBB se compró y vendió antes de su split 4:1; sus cierres se descargaron después, ya divididos."""
    _, account, ins = world
    other = Instrument.objects.create(asset_class="STOCK", name="BBB", quantity_scale=8)
    InstrumentIdentifier.objects.create(instrument=other, kind="TICKER", value="BBB")
    record_buy(account=account, instrument=ins, quantity=D(1), price=D(100), executed_at=at(6, 1))
    record_buy(account=account, instrument=other, quantity=D(1), price=D(buy), executed_at=at(6, 2))
    record_sell(account=account, instrument=other, quantity=D(1), price=D(sell), executed_at=at(6, 4))
    closes(ins, ((6, 1), 100), ((6, 2), 100), ((6, 3), 100), ((6, 4), 100))
    closes(other, ((6, 2), 100), ((6, 3), 105), ((6, 4), 110))


def test_un_split_posterior_a_la_venta_no_reduce_el_valor_de_entonces(world):
    sold_before_split(world, buy=400, sell=436)
    doc = value_history(world[0])["documented"]
    assert [p["value"] for p in doc["points"]] == ["100.00", "500.00", "520.00", "100.00"]
    assert (doc["gain"], doc["split_adjusted"]) == ("36.00", "BBB")


def test_un_precio_que_no_encaja_con_un_split_no_es_evaluable(world):
    sold_before_split(world, buy=175, sell=190)
    doc = value_history(world[0])["documented"]
    assert "BBB no concuerda" in doc["reason"] and "points" not in doc


def test_sin_split_no_se_marca_ningun_ajuste(world):
    sold_before_split(world, buy=101, sell=112)
    doc = value_history(world[0])["documented"]
    assert doc["split_adjusted"] == "" and doc["points"][2]["value"] == "205.00"


def test_la_api_exige_sesion(world):
    user, _, _ = world
    url = "/api/v1/portfolio/history"
    assert APIClient().get(url).status_code in (401, 403)
    client = APIClient()
    client.force_authenticate(user)
    assert client.get(url).json()["documented"]["reason"]


def fund(ticker, *rows):
    ins = Instrument.objects.create(asset_class="ETF", name=ticker, quantity_scale=8)
    InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value=ticker)
    for day, adjusted in rows:
        # El cierre sin ajustar no debe usarse: ignora los dividendos del fondo.
        DailyClose.objects.create(
            instrument=ins, date=at(*day).date(), close=D(999), adj_close=D(adjusted), currency="USD", provider="T"
        )  # fmt: skip


def test_el_mismo_dinero_en_el_indice(world):
    user, account, ins = world
    record_buy(account=account, instrument=ins, quantity=D(1), price=D(100), executed_at=at(6, 1))
    record_buy(account=account, instrument=ins, quantity=D(1), price=D(100), executed_at=at(7, 1))
    record_sell(account=account, instrument=ins, quantity=D(1), price=D(150), executed_at=at(7, 10))
    closes(ins, ((6, 1), 100), ((7, 1), 100), ((7, 10), 150))
    fund("VOO", ((6, 1), 50), ((7, 1), 100), ((7, 10), 110))
    doc = value_history(user)["documented"]
    b = doc["benchmark"]
    # 100 a 50 son 2 títulos; 100 más a 100, otro: 3 × 110 = 330. Se vende la mitad de la cartera: salen y quedan 165.
    assert [p["value"] for p in b["points"]] == ["100.00", "300.00", "165.00"]
    assert (b["end_value"], b["gain"], b["twr_pct"]) == ("165.00", "130.00", "120.00")
    assert (doc["gain"], b["difference"], b["ticker"]) == ("100.00", "-30.00", "VOO")
    assert (
        b["money_pct"] is None and "flows" not in b
    )  # +65 % en un mes: anualizado no es una cifra razonable


def test_vender_todo_y_volver_a_comprar_no_deja_el_indice_en_negativo(world):
    user, account, ins = world
    record_buy(account=account, instrument=ins, quantity=D(1), price=D(100), executed_at=at(6, 1))
    record_sell(account=account, instrument=ins, quantity=D(1), price=D(300), executed_at=at(6, 10))
    record_buy(account=account, instrument=ins, quantity=D(1), price=D(300), executed_at=at(7, 1))
    closes(ins, ((6, 1), 100), ((6, 10), 300), ((7, 1), 300))
    fund("VOO", ((6, 1), 100), ((6, 10), 100), ((7, 1), 100))
    b = value_history(user)["documented"]["benchmark"]
    assert [p["value"] for p in b["points"]] == ["100.00", "0.00", "300.00"] and b["gain"] == "0.00"


def test_sin_cierres_del_fondo_se_dice_y_se_prueba_con_el_siguiente(world):
    user, account, ins = world
    record_buy(account=account, instrument=ins, quantity=D(1), price=D(100), executed_at=at(6, 1))
    record_buy(account=account, instrument=ins, quantity=D(1), price=D(100), executed_at=at(7, 1))
    closes(ins, ((6, 1), 100), ((7, 1), 100))
    fund("VOO", ((7, 1), 100))
    doc = value_history(user)["documented"]
    assert "faltan cierres de VOO" in doc["benchmark"]["reason"] and doc["gain"] == "0.00"
    fund("SPY", ((6, 1), 100), ((7, 1), 101))
    assert value_history(user)["documented"]["benchmark"]["ticker"] == "SPY"
