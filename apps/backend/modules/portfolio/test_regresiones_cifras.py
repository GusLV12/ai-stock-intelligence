"""Regresiones de la auditoría sobre cifras y exportación (datos ficticios)."""

import json
from datetime import UTC, datetime
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from modules.accounts.models import InvestmentAccount
from modules.imports.exports import export_csv, export_json
from modules.imports.services import preview_import
from modules.instruments.models import Instrument, InstrumentIdentifier

from .fiscal import sales_for_year
from .performance import money_weighted_return
from .services import ledger_cash, record_buy, record_cash_event, record_sell

T1 = datetime(2026, 1, 5, 15, tzinfo=UTC)
T2 = datetime(2026, 3, 5, 15, tzinfo=UTC)
T3 = datetime(2026, 6, 5, 15, tzinfo=UTC)


def owner(name="cifras"):
    user = get_user_model().objects.create_user(name, password="x")
    return InvestmentAccount.objects.create(owner=user, name="GBM", broker="GBM_USA")


def stock(ticker="AAA"):
    ins = Instrument.objects.create(asset_class="STOCK", name=ticker, quantity_scale=8)
    InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value=ticker)
    return ins


@pytest.mark.django_db
def test_con_movimientos_estimados_no_hay_xirr_y_la_venta_queda_marcada():
    acc, ins = owner(), stock()
    record_buy(account=acc, instrument=ins, quantity=D(2), price=D(10), executed_at=T1, origin="IMPORT")
    record_sell(account=acc, instrument=ins, quantity=D(1), price=D(20), executed_at=T2, origin="SNAPSHOT")
    result = money_weighted_return([acc.id], "USD", D(15), T3, True)
    assert result["xirr_pct"] is None and "estimados" in result["reason"]
    assert any("estimados" in p for p in sales_for_year(acc.owner, 2026)[0]["pending"])


@pytest.mark.django_db
def test_una_posicion_cerrada_no_cuenta_como_posicion_pero_conserva_su_resultado():
    acc, ins = owner(), stock()
    record_buy(account=acc, instrument=ins, quantity=D(1), price=D(10), executed_at=T1)
    record_sell(account=acc, instrument=ins, quantity=D(1), price=D(12), executed_at=T2)
    client = APIClient()
    client.force_authenticate(acc.owner)
    data = client.get("/api/v1/portfolio/dashboard").json()
    assert data["positions"] == [] and data["unpriced_positions"] == 0
    assert D(data["totals_by_currency"]["USD"]["realized_pnl"]) == 2


@pytest.mark.django_db
def test_el_efectivo_solo_es_completo_si_los_depositos_explican_las_compras():
    sin_deposito = owner("a")
    record_cash_event(account=sin_deposito, kind="DIVIDEND", amount=D(3), occurred_at=T1, instrument=stock())
    assert ledger_cash(sin_deposito)["complete"] is False
    faltan = owner("b")
    record_buy(account=faltan, instrument=stock("BBB"), quantity=D(1), price=D(100), executed_at=T1)
    record_cash_event(account=faltan, kind="DEPOSIT", amount=D(500), occurred_at=T2)
    assert ledger_cash(faltan)["complete"] is False
    bien = owner("c")
    record_cash_event(account=bien, kind="DEPOSIT", amount=D(500), occurred_at=T1)
    record_buy(account=bien, instrument=stock("CCC"), quantity=D(1), price=D(100), executed_at=T1)
    assert ledger_cash(bien) == {"amount": D(400), "complete": True}


@pytest.mark.django_db
def test_la_exportacion_se_puede_reimportar_incluye_efectivo_y_neutraliza_formulas():
    acc, ins = owner(), stock()
    record_buy(
        account=acc, instrument=ins, quantity=D(1), price=D(1), executed_at=T1,
        origin="SNAPSHOT", broker_reference="=1+1",
    )  # fmt: skip
    record_cash_event(account=acc, kind="DEPOSIT", amount=D(5), occurred_at=T1)
    text = export_csv(acc)
    assert "'=1+1" in text and ",=1+1" not in text
    assert json.loads(export_json(acc))["cash_events"][0]["kind"] == "DEPOSIT"
    batch = preview_import(owner("otro"), text.encode(), "x.csv")
    assert [r.status for r in batch.rows.all()] == ["VALID"]
