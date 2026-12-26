from datetime import UTC, date, datetime
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from modules.accounts.models import InvestmentAccount
from modules.instruments.models import Instrument
from modules.portfolio.broker_costs import commissions, exchange
from modules.portfolio.models import CashEvent, ExchangedPesos, Transaction
from modules.portfolio.services import record_buy, record_sell, reverse_transaction
from modules.pricing.services import record_fx

URL = "/api/v1/portfolio/broker-costs"
MAR3 = datetime(2026, 3, 3, 18, tzinfo=UTC)  # martes


@pytest.fixture
def account(db):
    user = get_user_model().objects.create_user("ana", password="x")
    return InvestmentAccount.objects.create(owner=user, name="GBM", broker="GBM_USA")


@pytest.fixture
def client(account):
    found = APIClient()
    found.force_authenticate(account.owner)
    return found


def cash(account, kind="DEPOSIT", amount="100", when=MAR3, **kw):
    return CashEvent.objects.create(
        account=account, kind=kind, amount=D(amount), currency="USD", occurred_at=when, **kw
    )


def fix(day, rate):
    record_fx("USD", "MXN", D(rate), "BANXICO_FIX", datetime(2026, 3, day, 18, tzinfo=UTC))


def trade(fn, account, ins, quantity, price, fees, when, **kw):
    return fn(
        account=account, instrument=ins, quantity=D(quantity), price=D(price), fees=D(fees), executed_at=when, **kw
    )  # fmt: skip


def test_comisiones_por_anio_sin_lo_estimado_ni_lo_revertido(account):
    ins = Instrument.objects.create(asset_class="STOCK", name="AAA", quantity_scale=8)
    # 31 de diciembre a las 7 p. m. en México: en UTC ya es el año siguiente.
    trade(record_buy, account, ins, 10, 100, 2, datetime(2026, 1, 1, 1, tzinfo=UTC))
    trade(record_sell, account, ins, 5, 100, 1, MAR3)
    trade(record_buy, account, ins, 1, 100, 0, MAR3, origin=Transaction.Origin.SNAPSHOT)
    reverse_transaction(trade(record_buy, account, ins, 1, 100, 50, MAR3))
    data = commissions(account.owner)["USD"]
    assert (data["count"], data["traded"], data["fees"], data["pct"]) == (2, "1500.00", "3.00", "0.20")
    assert data["estimated"] == 1
    assert [(y["year"], y["fees"]) for y in data["years"]] == [(2026, "1.00"), (2025, "2.00")]


def test_deposito_cuesta_de_mas_y_retiro_da_de_menos(account, client):
    fix(3, "20")
    deposit, withdrawal, other = cash(account), cash(account, "WITHDRAWAL", "50"), cash(account)
    assert client.put(f"{URL}/{deposit.id}", {"pesos": "2020"}, format="json").status_code == 200
    data = client.put(f"{URL}/{withdrawal.id}", {"pesos": "990"}, format="json").json()
    by_kind = {r["kind"]: r for r in data["rows"]}
    assert (by_kind["DEPOSIT"]["rate"], by_kind["DEPOSIT"]["cost"], by_kind["DEPOSIT"]["cost_pct"]) == (
        "20.2000",
        "20.00",
        "1.00",
    )
    assert (by_kind["WITHDRAWAL"]["rate"], by_kind["WITHDRAWAL"]["cost"]) == ("19.8000", "10.00")
    assert data["summary"] == {"count": 2, "cost": "30.00", "pct": "1.00"}
    assert [p["id"] for p in data["pending"]] == [other.id]


def test_usa_el_fix_del_dia_del_cambio(account, client):
    fix(2, "19")
    fix(3, "20")
    event = cash(account)
    body = {"pesos": "1919", "exchanged_on": "2026-03-02"}
    (row,) = client.put(f"{URL}/{event.id}", body, format="json").json()["rows"]
    assert (row["fix"], row["fix_date"], row["cost"]) == ("19.0000", "2026-03-02", "19.00")


def test_un_cambio_exacto_al_fix_cuesta_cero(account, client):
    fix(3, "20")
    data = client.put(f"{URL}/{cash(account).id}", {"pesos": "2000"}, format="json").json()
    assert (data["rows"][0]["cost"], data["rows"][0]["cost_pct"]) == ("0.00", "0.00")


def test_sin_fix_guarda_los_pesos_pero_no_inventa_el_costo(account, client):
    data = client.put(f"{URL}/{cash(account).id}", {"pesos": "2020"}, format="json").json()
    assert (data["rows"][0]["rate"], data["rows"][0]["fix"], data["rows"][0]["cost"]) == (
        "20.2000",
        None,
        None,
    )
    assert data["summary"] is None


@pytest.mark.parametrize(
    "body",
    [
        {"pesos": "20200"},  # un cero de más
        {"pesos": "0"},
        {"pesos": "abc"},
        {},
        {"pesos": "2020", "exchanged_on": "2026-01-02"},
        {"pesos": "2020", "exchanged_on": "2999-01-01"},
    ],
)
def test_rechaza_lo_que_no_cuadra(account, client, body):
    fix(3, "20")
    assert client.put(f"{URL}/{cash(account).id}", body, format="json").status_code == 400
    assert not ExchangedPesos.objects.exists()


def test_corregir_y_quitar_no_tocan_el_movimiento(account, client):
    fix(3, "20")
    event = cash(account)
    client.put(f"{URL}/{event.id}", {"pesos": "2020", "exchanged_on": "2026-03-03"}, format="json")
    data = client.put(f"{URL}/{event.id}", {"pesos": "2010"}, format="json").json()
    assert [(r["pesos"], r["exchanged_on"]) for r in data["rows"]] == [("2010.00", None)]
    assert client.delete(f"{URL}/{event.id}").json()["rows"] == []
    event.refresh_from_db()
    assert (event.amount, event.status) == (D(100), "CONFIRMED")


def test_solo_lo_propio_y_vigente(account, client):
    other = get_user_model().objects.create_user("eva", password="x")
    foreign = cash(InvestmentAccount.objects.create(owner=other, name="B", broker="GBM_USA"))
    reversed_ = cash(account, status="REVERSED")
    ExchangedPesos.objects.create(event=reversed_, pesos=D(2020), exchanged_on=date(2026, 3, 3))
    for event in (foreign, reversed_, cash(account, "DIVIDEND")):
        assert client.put(f"{URL}/{event.id}", {"pesos": "2020"}, format="json").status_code == 404
        assert client.delete(f"{URL}/{event.id}").status_code == 404
    assert exchange(account.owner) == {"rows": [], "pending": [], "summary": None}
    assert client.get(URL).json()["commissions"] == {}
