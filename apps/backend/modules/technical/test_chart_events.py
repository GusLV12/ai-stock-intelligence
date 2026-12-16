from datetime import UTC, datetime
from decimal import Decimal as D
from zoneinfo import ZoneInfo

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from modules.accounts.models import InvestmentAccount
from modules.instruments.models import Instrument, InstrumentIdentifier
from modules.intelligence.thesis_models import InvestmentThesis
from modules.portfolio.services import (
    get_position,
    record_buy,
    record_cash_event,
    record_sell,
    record_split,
    reverse_transaction,
)
from modules.technical.test_api import client_for
from modules.valuations.models import Valuation

URL = "/api/v1/technical/chart-events"


def at(day, hour=17):  # 17:00 UTC = mediodía en Nueva York
    return datetime.fromisoformat(f"{day}T{hour:02d}:00:00").replace(tzinfo=UTC)


@pytest.fixture
def world(db):
    user = get_user_model().objects.create_user("graficador", password="x")
    a = InvestmentAccount.objects.create(owner=user, name="GBM", broker="GBM_USA")
    b = InvestmentAccount.objects.create(owner=user, name="Otra", broker="GBM_USA")
    ins = Instrument.objects.create(name="Ejemplo", asset_class="STOCK", currency="USD")
    InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value="EJM")
    return user, a, b, ins


def test_operaciones_dividendos_y_split_del_libro(world):
    user, a, b, ins = world
    record_buy(
        account=a, instrument=ins, quantity=D(10), price=D(100), fees=D(1), executed_at=at("2026-03-02")
    )
    record_buy(account=b, instrument=ins, quantity=D(5), price=D(130), executed_at=at("2026-04-01"))
    record_sell(account=a, instrument=ins, quantity=D(4), price=D(150), executed_at=at("2026-05-04", 20))
    wrong = record_buy(account=a, instrument=ins, quantity=D(1), price=D(1), executed_at=at("2026-05-05"))
    reverse_transaction(wrong)
    record_cash_event(
        account=a, kind="DIVIDEND", amount=D("2.5"), occurred_at=at("2026-06-15"), instrument=ins
    )
    record_split(account=a, instrument=ins, ratio=D(2), effective_at=at("2026-07-01", 13))

    data = client_for(user).get(f"{URL}?instrument_id={ins.id}").json()
    assert [(t["date"], t["side"], t["quantity"], t["price"]) for t in data["trades"]] == [
        ("2026-03-02", "BUY", "10", "100"),
        ("2026-04-01", "BUY", "5", "130"),
        ("2026-05-04", "SELL", "4", "150"),
    ]
    assert data["trades"][1]["account"] == "Otra" and data["reversed_excluded"] == 1
    assert data["dividends"] == [
        {"id": data["dividends"][0]["id"], "date": "2026-06-15", "kind": "DIVIDEND", "amount": "2.5",
         "currency": "USD", "account": "GBM"}
    ]  # fmt: skip
    assert [(s["date"], s["ratio"]) for s in data["splits"]] == [("2026-07-01", "2")]
    # Costo promedio de las dos cuentas: en GBM quedan 6 de 10 títulos (1001 × 6/10 = 600.6), que el split
    # vuelve 12 sin cambiar el costo; en Otra, 5 títulos por 650. Total: 1250.6 / 17.
    position = data["position"]
    assert position["quantity"] == "17" and position["accounts"] == 2
    assert D(position["average_cost"]) == (D("1250.6") / 17).quantize(D("0.0001"))
    assert data["fair_value"] is None and data["theses"] == []


def test_mismo_dia_que_movimientos(world):
    user, a, _, ins = world
    # 02:00 UTC del 3 de marzo todavía es 2 de marzo en Ciudad de México, como lo muestra Movimientos.
    record_buy(account=a, instrument=ins, quantity=D(1), price=D(10), executed_at=at("2026-03-03", 2))
    # Una compra capturada a mano se guarda a mediodía de Nueva York: cae en su día en cualquier zona.
    capture = datetime(2026, 3, 5, 12, tzinfo=ZoneInfo("America/New_York"))
    record_buy(account=a, instrument=ins, quantity=D(1), price=D(10), executed_at=capture)
    dates = [t["date"] for t in client_for(user).get(f"{URL}?instrument_id={ins.id}").json()["trades"]]
    assert dates == ["2026-03-02", "2026-03-05"]


def test_costo_igual_al_libro(world):
    user, a, _, ins = world
    record_buy(
        account=a, instrument=ins, quantity=D(3), price=D("10.5"), fees=D("0.3"), executed_at=at("2026-03-02")
    )
    data = client_for(user).get(f"{URL}?instrument_id={ins.id}").json()["position"]
    assert data["currency"] == "USD"
    assert D(data["average_cost"]) == get_position(a, ins).average_cost.quantize(D("0.0001"))


def test_valuacion_con_datos_no_numericos_no_rompe(world):
    user, _, _, ins = world
    Valuation.objects.create(user=user, instrument=ins, model_version="v0", inputs={},
                             output={"evaluable": True, "central_value": "N/A", "valuation_range": None})  # fmt: skip
    fv = client_for(user).get(f"{URL}?instrument_id={ins.id}").json()["fair_value"]
    assert fv["central_value"] is None and fv["low"] is None


def test_fair_value_mas_reciente_y_tesis(world):
    user, _, _, ins = world
    base = {"evaluable": True, "currency": "USD", "market_price": "100"}
    Valuation.objects.create(user=user, instrument=ins, model_version="v1", inputs={},
                             output={**base, "central_value": "90", "valuation_range": {"low": "80", "high": "95"}})  # fmt: skip
    Valuation.objects.create(user=user, instrument=ins, label="Revisión", model_version="v1", inputs={},
                             output={**base, "central_value": "120.50", "valuation_range": {"low": "110", "high": "130"}})  # fmt: skip
    InvestmentThesis.objects.create(
        user=user,
        instrument=ins,
        title="Crecimiento de nube",
        thesis="t",
        risks="r",
        invalidation="i",
        price=D("99.5"),
    )
    data = client_for(user).get(f"{URL}?instrument_id={ins.id}").json()
    fv = data["fair_value"]
    assert (fv["label"], fv["central_value"], fv["low"], fv["high"], fv["saved"]) == (
        "Revisión",
        "120.5",
        "110",
        "130",
        2,
    )
    assert [(t["title"], t["price"]) for t in data["theses"]] == [("Crecimiento de nube", "99.5")]
    assert data["position"] is None


def test_solo_lo_del_usuario_y_con_sesion(world):
    user, a, _, ins = world
    record_buy(account=a, instrument=ins, quantity=D(1), price=D(10), executed_at=at("2026-03-02"))
    Valuation.objects.create(
        user=user, instrument=ins, model_version="v1", inputs={}, output={"central_value": "9"}
    )
    other = client_for(get_user_model().objects.create_user("ajeno", password="x"))
    data = other.get(f"{URL}?instrument_id={ins.id}").json()
    assert data["trades"] == [] and data["fair_value"] is None and data["position"] is None
    assert APIClient().get(f"{URL}?instrument_id={ins.id}").status_code in (401, 403)
    assert client_for(user).get(f"{URL}?instrument_id=abc").status_code == 400
    assert client_for(user).get(f"{URL}?instrument_id=999999").status_code == 400


def test_notas_con_texto_en_una_fecha(world):
    user, _, _, ins = world
    client = client_for(user)
    url = "/api/v1/technical/drawings"
    note = {"instrument_id": ins.id, "kind": "note", "points": [{"time": "2026-03-02", "price": "100"}]}
    assert client.post(url, {**note, "text": "   "}, format="json").status_code == 400
    response = client.post(url, {**note, "text": "  Reporte trimestral  "}, format="json")
    assert response.status_code == 201, response.data
    assert response.json()["text"] == "Reporte trimestral"
    assert (
        client.post(url, {**note, "text": "x", "points": note["points"] * 2}, format="json").status_code
        == 400
    )
    level = client.post(url, {**note, "kind": "horizontal", "text": "se ignora"}, format="json").json()
    assert level["text"] == ""
