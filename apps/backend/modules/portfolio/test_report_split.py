"""Un split posterior al reporte de GBM: mismos pesos y mismo costo total, con títulos y precios en la base nueva."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from modules.accounts.models import InvestmentAccount
from modules.imports.models import PositionSnapshot, SnapshotLine
from modules.instruments.models import Instrument, InstrumentIdentifier
from modules.intelligence.holdings import load_holdings
from modules.pricing.services import record_price
from modules.technical.models import TechnicalClose

from .dashboard import report_dashboard

SPLIT = date(2026, 11, 12)
REPORT = datetime(2026, 11, 10, 18, tzinfo=UTC)


@pytest.fixture
def ctx(db):
    user = get_user_model().objects.create_user("ana")
    account = InvestmentAccount.objects.create(owner=user, name="GBM", broker="GBM_USA")
    ins = Instrument.objects.create(asset_class="STOCK", name="AAA", quantity_scale=8)
    InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value="AAA")
    snap = PositionSnapshot.objects.create(account=account, file_sha256="a" * 64, as_of=REPORT)
    line = SnapshotLine.objects.create(
        snapshot=snap, ticker="AAA", quantity=D(10), average_cost=D(80), market_price=D(100),
        market_value=D(1000), raw=[],
    )  # fmt: skip
    return user, ins, line


def closes(ins, after_split=True):
    for i in range(8 if after_split else 4):
        day = date(2026, 11, 7) + timedelta(i)
        TechnicalClose.objects.create(
            instrument=ins, date=day, close=100 if day < SPLIT else 50, adj_close=50 if after_split else 100,
            currency="USD", provider="P",
        )  # fmt: skip


def only(user):
    (row,) = report_dashboard(user)["positions"]
    return row


def test_titulos_y_costo_en_la_base_nueva(ctx):
    user, ins, line = ctx
    closes(ins)
    row = only(user)  # todavía sin precio nuevo: el valor del reporte no cambia
    assert (row["quantity"], row["average_cost"], row["market_price"]) == ("20", "40.00", "50.00")
    assert (row["market_value"], row["cost_basis"], row["split_ratio"]) == ("1000.00", "800.00", "2")
    record_price(ins, D(55), "YAHOO_UNOFFICIAL", datetime(2026, 11, 15, 18, tzinfo=UTC))
    row = only(user)
    assert (row["market_value"], row["unrealized_pnl"]) == ("1100.00", "300.00")
    (h,) = [h for h in load_holdings(user)["holdings"] if h.ticker == "AAA"]
    assert (h.quantity, h.value) == (20, 1100)
    api = APIClient()
    api.force_authenticate(user)
    pos = api.get(f"/api/v1/technical/chart-events?instrument_id={ins.id}").json()["position"]
    assert (pos["quantity"], pos["average_cost"], pos["split_ratio"]) == ("20", "40", "2")
    line.refresh_from_db()
    assert (line.quantity, line.average_cost, line.market_price) == (10, 80, 100)  # lo guardado no cambia


def test_un_precio_anterior_al_split_no_se_mezcla_con_los_titulos_nuevos(ctx):
    user, ins, _ = ctx
    closes(ins)
    record_price(ins, D(99), "YAHOO_UNOFFICIAL", datetime(2026, 11, 11, 18, tzinfo=UTC))
    row = only(user)
    assert (row["market_value"], row["price_provider"]) == ("1000.00", "GBM_REPORT")


def test_sin_historial_del_split_no_se_usa_el_precio_nuevo(ctx):
    user, ins, _ = ctx
    closes(ins, after_split=False)
    record_price(ins, D(51), "YAHOO_UNOFFICIAL", datetime(2026, 11, 15, 18, tzinfo=UTC))
    row = only(user)  # 10 títulos a 51 habrían mostrado la mitad del valor
    assert (row["market_value"], row["price_provider"], row["split_ratio"]) == ("1000.00", "GBM_REPORT", None)


def test_una_caida_real_que_el_historial_muestra_si_se_usa(ctx):
    user, ins, _ = ctx
    closes(ins, after_split=False)
    TechnicalClose.objects.create(
        instrument=ins, date=date(2026, 11, 13), close=62, adj_close=62, currency="USD", provider="P"
    )
    record_price(ins, D(61), "YAHOO_UNOFFICIAL", datetime(2026, 11, 15, 18, tzinfo=UTC))
    assert only(user)["market_value"] == "610.00"
