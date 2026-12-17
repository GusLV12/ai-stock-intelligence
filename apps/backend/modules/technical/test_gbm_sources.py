from datetime import UTC, datetime
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model

from modules.accounts.models import InvestmentAccount
from modules.imports.models import ImportBatch, ImportRow, PositionSnapshot, SnapshotLine
from modules.instruments.models import Instrument, InstrumentIdentifier
from modules.intelligence.holdings import load_holdings
from modules.mcp_access.services import McpError, create_credential
from modules.mcp_access.tools import get_transactions, list_positions, portfolio_summary
from modules.portfolio.services import record_buy
from modules.technical.api import _held_instrument_ids
from modules.technical.portfolio_refresh import _portfolio
from modules.technical.test_api import client_for

DAY = datetime(2026, 1, 5, 17, tzinfo=UTC)


@pytest.fixture
def gbm(db):
    user = get_user_model().objects.create_user("fuentes")
    account = InvestmentAccount.objects.create(owner=user, name="GBM", broker="GBM_USA")
    other = InvestmentAccount.objects.create(owner=user, name="Otra", broker="GBM_USA")
    aaa = Instrument.objects.create(name="AAA", asset_class="STOCK", quantity_scale=8)
    bbb = Instrument.objects.create(name="BBB", asset_class="STOCK", quantity_scale=8)
    for ins in (aaa, bbb):
        InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value=ins.name)
    record_buy(account=account, instrument=aaa, quantity=D(9), price=D(5), executed_at=DAY, origin="OPENING")
    record_buy(account=other, instrument=aaa, quantity=D(50), price=D(7), executed_at=DAY)
    snapshot = PositionSnapshot.objects.create(account=account, as_of=DAY, file_sha256="c" * 64)
    SnapshotLine.objects.create(snapshot=snapshot, ticker="AAA", quantity=D(3), average_cost=D(10),
                                market_price=D(12), market_value=D(36), raw=[])  # fmt: skip
    SnapshotLine.objects.create(snapshot=snapshot, ticker="BBB", quantity=D(2), average_cost=D(5),
                                market_price=D(7), market_value=D(14), raw=[])  # fmt: skip
    return user, account, other, aaa, bbb


def test_exposicion_usa_reporte_gbm_sin_sumar_saldo_del_libro(gbm):
    user, account, _, aaa, bbb = gbm
    data = load_holdings(user, [account.id])
    holdings = {h.ticker: h for h in data["holdings"]}
    assert {key: value.quantity for key, value in holdings.items()} == {"AAA": D(3), "BBB": D(2)}
    assert holdings["AAA"].value == D(36)
    assert holdings["AAA"].position_source == "GBM_REPORT" and holdings["AAA"].position_as_of == DAY
    assert {h.instrument_id for h in holdings.values()} == {aaa.id, bbb.id}
    assert {instrument.id for instrument in _portfolio(user)} == {aaa.id, bbb.id}
    assert all(item["position_source"] == "GBM_REPORT" for item in data["provenance"]["prices"])


def test_mcp_reporte_respeta_cuentas_autorizadas(gbm):
    user, account, other, _, _ = gbm
    cred, _ = create_credential(user, "prueba", ["portfolio:read"], [account])
    data = list_positions(cred)
    assert {p["ticker"]: D(p["quantity"]) for p in data["positions"]} == {"AAA": D(3), "BBB": D(2)}
    assert data["report"]["as_of"] == DAY
    summary = portfolio_summary(cred)
    assert summary["position_count"] == 2 and "asesoría" in summary["disclaimer"]
    multi, _ = create_credential(user, "varias", ["portfolio:read"], [account, other])
    with pytest.raises(McpError, match="combina cuentas"):
        list_positions(multi)


def test_grafico_usa_excel_y_muestra_pdf_cubierto_sin_crear_otra_compra(gbm):
    user, account, _, aaa, _ = gbm
    event = {"kind": "TRADE", "ticker": "AAA", "reference": "DW-prueba", "operation": "BUY",
             "trade_date": "2025-12-01", "executed_at": "2025-12-01T17:00:00+00:00", "quantity": "1", "price": "8", "fees": "0",
             "currency": "USD", "time_inferred": True}  # fmt: skip
    for i in range(2):
        batch = ImportBatch.objects.create(account=account, source="DRIVEWEALTH_PDF",
                                           file_sha256=str(i) * 64, status="CONFIRMED")  # fmt: skip
        ImportRow.objects.create(batch=batch, row_number=2, raw=event, normalized=event,
                                 status="COVERED")  # fmt: skip
    data = client_for(user).get(f"/api/v1/technical/chart-events?instrument_id={aaa.id}").json()
    own = [trade for trade in data["trades"] if trade["account"] == "GBM"]
    assert len(own) == 1 and own[0]["origin"] == "PDF_COVERED" and own[0]["historical"]
    assert data["position"]["quantity"] == "53"  # 3 del reporte y 50 de la otra cuenta
    assert "reporte GBM" in data["position"]["source"] and data["position"]["report_as_of"]
    assert not any(trade["origin"] == "OPENING" for trade in data["trades"])
    assert _held_instrument_ids(user) == {aaa.id, gbm[4].id}
    movements = client_for(user).get(f"/api/v1/portfolio/movements?account={account.id}").json()["results"]
    covered = [m for m in movements if m["origin"] == "PDF_COVERED"]
    assert len(covered) == 1 and covered[0]["amount"] is None and covered[0]["historical"]
    opening = next(m for m in movements if m["origin"] == "OPENING")
    assert opening["amount"] is None and opening["type"] == "OPENING"
    buys = (
        client_for(user).get(f"/api/v1/portfolio/movements?account={account.id}&type=BUY").json()["results"]
    )
    assert len(buys) == 1 and buys[0]["origin"] == "PDF_COVERED"
    cred, _ = create_credential(user, "historial", ["portfolio:read"], [account])
    txs = get_transactions(cred, start="2025-12-01", end="2025-12-31")["transactions"]
    assert len(txs) == 1 and txs[0]["origin"] == "PDF_COVERED" and txs[0]["historical"]


def test_ticker_ambiguo_no_se_atribuye_a_un_instrumento(gbm):
    user, account, _, aaa, _ = gbm
    duplicate = Instrument.objects.create(name="Otra emisora", market="OTRO", asset_class="STOCK")
    InstrumentIdentifier.objects.create(instrument=duplicate, kind="TICKER", value="AAA")
    positions = {h.ticker: h for h in load_holdings(user, [account.id])["holdings"]}
    assert positions["AAA"].instrument_id is None
    assert (
        client_for(user)
        .get(f"/api/v1/technical/chart-events?instrument_id={aaa.id}")
        .json()["position"]["source"]
        == "libro contable"
    )


def test_moneda_diferente_no_atribuye_el_reporte_al_instrumento(gbm):
    user, account, _, aaa, _ = gbm
    aaa.currency = "MXN"
    aaa.save(update_fields=["currency"])
    holdings = {h.ticker: h for h in load_holdings(user, [account.id])["holdings"]}
    assert holdings["AAA"].instrument_id is None
    position = (
        client_for(user).get(f"/api/v1/technical/chart-events?instrument_id={aaa.id}").json()["position"]
    )
    assert position["quantity"] == "50" and position["source"] == "libro contable"
