import random
from datetime import UTC, datetime
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from modules.accounts.models import InvestmentAccount
from modules.instruments.models import Instrument, InstrumentIdentifier
from modules.portfolio import by_year as module
from modules.portfolio.by_year import by_year
from modules.portfolio.services import record_buy, record_cash_event, record_sell, reverse_transaction

URL = "/api/v1/portfolio/by-year"


def at(year, month=6, day=15, hour=18):
    return datetime(year, month, day, hour, tzinfo=UTC)


@pytest.fixture
def ctx(db):
    user = get_user_model().objects.create_user("ana", password="x")
    client = APIClient()
    client.force_authenticate(user)
    account = InvestmentAccount.objects.create(owner=user, name="GBM", broker="GBM_USA")
    ins = Instrument.objects.create(asset_class="STOCK", name="AAA", quantity_scale=8)
    InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value="AAA")
    return client, account, ins


def test_cada_movimiento_cuenta_en_su_ano(ctx):
    client, account, ins = ctx
    base = {"account": account, "instrument": ins}
    record_cash_event(account=account, kind="DEPOSIT", amount=D(1000), occurred_at=at(2024))
    record_cash_event(account=account, kind="WITHDRAWAL", amount=D(100), occurred_at=at(2025))
    record_buy(**base, quantity=D(10), price=D(20), fees=D(1), executed_at=at(2024))
    record_buy(**base, quantity=D(1), price=D(30), executed_at=at(2025, 11), origin="SNAPSHOT")
    record_sell(**base, quantity=D(5), price=D(30), fees=D(2), executed_at=at(2025))
    record_cash_event(account=account, kind="DIVIDEND", amount=D(10), occurred_at=at(2025), instrument=ins)
    record_cash_event(account=account, kind="WITHHOLDING", amount=D(1), occurred_at=at(2025), instrument=ins)
    body = client.get(URL).json()["USD"]
    new, old = body["years"]
    assert (new["year"], old["year"]) == (2025, 2024)
    assert (old["net"], old["bought"], old["sold"], old["fees"]) == ("1000.00", "200.00", "0.00", "1.00")
    assert (new["net"], new["bought"], new["sold"], new["fees"]) == ("-100.00", "30.00", "150.00", "2.00")
    # 5 de 10 títulos que costaron 201 con comisión: 148 - 100.50
    assert (new["dividends"], new["realized"], new["estimated"], old["estimated"]) == ("9.00", "47.50", 1, 0)
    assert new["gain"] is None and body["to"] is None  # hay un estimado dentro del periodo: sin resultado


def test_el_ano_es_el_de_mexico_y_lo_revertido_no_cuenta(ctx):
    client, account, ins = ctx
    # 1 de enero a las 03:00 UTC todavía es 31 de diciembre en México.
    record_cash_event(account=account, kind="DEPOSIT", amount=D(50), occurred_at=at(2025, 1, 1, 3))
    bought = record_buy(account=account, instrument=ins, quantity=D(1), price=D(9), executed_at=at(2025))
    reverse_transaction(bought)
    rows = client.get(URL).json()["USD"]["years"]
    assert [(r["year"], r["net"]) for r in rows] == [(2024, "50.00")]


def test_une_el_resultado_de_la_evolucion(ctx, monkeypatch):
    client, account, ins = ctx
    record_buy(account=account, instrument=ins, quantity=D(1), price=D(10), executed_at=at(2025))
    mx = Instrument.objects.create(asset_class="STOCK", name="MMM", currency="MXN", quantity_scale=8)
    record_buy(
        account=account, instrument=mx, quantity=D(1), price=D(1), currency="MXN", executed_at=at(2025)
    )
    years = [{"year": 2025, "gain": "5.00", "twr_pct": "2.00", "index_pct": "1.00"}]
    documented = {
        "from": "2025-06-15",
        "to": "2025-09-30",
        "monthly": {"years": years},
        "from_pdf": {"count": 3},
    }
    monkeypatch.setattr(module, "value_history", lambda user: {"currency": "USD", "documented": documented})
    body = client.get(URL).json()
    usd = body["USD"]
    assert (usd["years"][0]["gain"], usd["years"][0]["index_pct"]) == ("5.00", "1.00")
    assert (usd["to"], usd["pending"]) == ("2025-09-30", 3)
    # El resultado es de las acciones en dólares: no se pega a otra moneda.
    assert (body["MXN"]["years"][0]["gain"], body["MXN"]["to"], body["MXN"]["pending"]) == (None, None, 0)


def test_los_anos_suman_el_total_al_azar(ctx):
    _, account, ins = ctx
    rng, cash, realized = random.Random(7), D(0), D(0)
    for year in range(2020, 2026):
        amount = D(rng.randint(1, 900))
        record_cash_event(account=account, kind="DEPOSIT", amount=amount, occurred_at=at(year))
        cash += amount
        record_buy(
            account=account, instrument=ins, quantity=D(4), price=D(rng.randint(5, 50)), executed_at=at(year)
        )
        sale = record_sell(
            account=account,
            instrument=ins,
            quantity=D(rng.randint(1, 3)),
            price=D(20),
            executed_at=at(year, 9),
        )
        realized += sum(d.realized_pnl for d in sale.disposals.all())
    rows = by_year(account.owner)["USD"].values()
    assert sum(r["deposits"] for r in rows) == cash and sum(r["realized"] for r in rows) == realized


def test_vacio_ajeno_y_sin_sesion(ctx):
    _client, account, ins = ctx
    record_buy(account=account, instrument=ins, quantity=D(1), price=D(10), executed_at=at(2025))
    other = APIClient()
    other.force_authenticate(get_user_model().objects.create_user("beto", password="x"))
    assert other.get(URL).json() == {}
    assert APIClient().get(URL).status_code in (401, 403)
