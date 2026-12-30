from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from modules.accounts.models import InvestmentAccount
from modules.imports.models import PositionSnapshot, SnapshotLine
from modules.instruments.models import Instrument, InstrumentIdentifier
from modules.portfolio.models import Transaction
from modules.portfolio.services import record_buy


@pytest.mark.django_db
def test_reporte_refleja_reduccion_y_ausencia_sin_crear_ventas():
    user = get_user_model().objects.create_user("prueba")
    account = InvestmentAccount.objects.create(owner=user, name="GBM", broker="GBM_USA")
    InvestmentAccount.objects.create(owner=user, name="Otra", broker="MERCADO_PAGO")
    for ticker in ("AAA", "BBB"):
        ins = Instrument.objects.create(asset_class="STOCK", name=ticker, quantity_scale=8)
        InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value=ticker)
        record_buy(
            account=account,
            instrument=ins,
            quantity=D(10),
            price=D(5),
            executed_at=datetime(2026, 1, 1, tzinfo=UTC),
        )
    old = PositionSnapshot.objects.create(
        account=account, file_sha256="a" * 64, as_of=datetime(2026, 1, 2, tzinfo=UTC)
    )
    latest = PositionSnapshot.objects.create(
        account=account, file_sha256="b" * 64, as_of=datetime(2026, 1, 3, tzinfo=UTC), cash_amount=D(5)
    )
    for ticker in ("AAA", "BBB"):
        SnapshotLine.objects.create(
            snapshot=old, ticker=ticker, quantity=D(10), average_cost=D(5), market_price=D(6), raw=[]
        )
    SnapshotLine.objects.create(
        snapshot=latest,
        ticker="AAA",
        quantity=D(4),
        average_cost=D(5),
        market_price=D(7),
        market_value=D("27.99"),
        raw=[],
    )
    client = APIClient()
    client.force_authenticate(user)
    result = client.get("/api/v1/portfolio/dashboard?source=report").json()
    assert [(p["ticker"], p["quantity"]) for p in result["positions"]] == [("AAA", "4")]
    assert {c["ticker"]: c["kind"] for c in result["report"]["changes"]} == {
        "AAA": "disminucion",
        "BBB": "ausente",
    }
    assert result["totals_by_currency"]["USD"]["market_value"] == "27.99"
    assert result["totals_by_currency"]["USD"]["total_value"] == "32.99"  # 27.99 + 5 de efectivo
    assert result["totals_by_currency"]["USD"]["realized_pnl"] is None
    assert result["performance"]["USD"]["xirr_pct"] is None
    assert Transaction.objects.filter(operation="SELL").count() == 0
    ledger = client.get("/api/v1/portfolio/dashboard").json()
    assert {p["ticker"] for p in ledger["positions"]} == {"AAA", "BBB"}
    other = APIClient()
    other.force_authenticate(get_user_model().objects.create_user("otra"))
    assert other.get("/api/v1/portfolio/dashboard?source=report").json()["positions"] == []


@pytest.mark.django_db
def test_reporte_incompleto_no_muestra_total_parcial_como_total_completo():
    user = get_user_model().objects.create_user("prueba")
    account = InvestmentAccount.objects.create(owner=user, name="GBM", broker="GBM_USA")
    snap = PositionSnapshot.objects.create(
        account=account, file_sha256="c" * 64, as_of=datetime(2026, 1, 3, tzinfo=UTC)
    )
    SnapshotLine.objects.create(
        snapshot=snap, ticker="AAA", quantity=D(1), average_cost=None, market_price=None, raw=[]
    )
    client = APIClient()
    client.force_authenticate(user)
    result = client.get("/api/v1/portfolio/dashboard?source=report").json()
    assert result["totals_by_currency"]["USD"]["market_value"] is None
    assert result["totals_by_currency"]["USD"]["total_value"] is None
    assert result["totals_by_currency"]["USD"]["cost_basis"] is None
    assert result["unpriced_positions"] == 1


def test_un_precio_posterior_actualiza_el_valor_sin_cambiar_cantidades(db):
    from modules.imports.snapshots import import_snapshot
    from modules.imports.test_snapshots import AS_OF, ROWS, make_xlsx
    from modules.instruments.models import Instrument, InstrumentIdentifier
    from modules.portfolio.dashboard import report_dashboard
    from modules.pricing.services import record_price

    user = get_user_model().objects.create_user("precios", password="x")
    account = InvestmentAccount.objects.create(owner=user, name="GBM", broker="GBM_USA")
    for ticker in ("AAA", "BBB"):
        ins = Instrument.objects.create(asset_class="STOCK", name=ticker, quantity_scale=8)
        InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value=ticker)
    import_snapshot(account, make_xlsx(ROWS), as_of=AS_OF)
    later = AS_OF + timedelta(days=1)
    by_ticker = {i.name: i for i in Instrument.objects.all()}
    record_price(by_ticker["AAA"], D(120), "YAHOO_UNOFFICIAL", later)
    record_price(by_ticker["BBB"], D("1.90"), "YAHOO_UNOFFICIAL", later)  # 10 veces menos: no se usa

    data = report_dashboard(user)
    rows = {r["ticker"]: r for r in data["positions"]}
    assert rows["AAA"]["market_price"] == "120.00" and rows["AAA"]["price_provider"] == "YAHOO_UNOFFICIAL"
    assert rows["AAA"]["quantity"] == str(ROWS[0][1]) and rows["AAA"]["market_value"] == "89.16"
    assert rows["BBB"]["market_price"] == "19.00" and rows["BBB"]["price_provider"] == "GBM_REPORT"
    assert data["prices"]["updated"] == 1


@pytest.mark.django_db
def test_el_libro_resume_dividendos_y_depositos_sin_contar_lo_revertido():
    from modules.portfolio.dashboard import build_dashboard
    from modules.portfolio.models import CashEvent

    user = get_user_model().objects.create_user("efectivo")
    account = InvestmentAccount.objects.create(owner=user, name="GBM", broker="GBM_USA")
    ins = Instrument.objects.create(asset_class="STOCK", name="AAA", quantity_scale=8)
    InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value="AAA")
    for day, kind, amount, status, issuer in (
        (1, "DEPOSIT", "100", "CONFIRMED", None),
        (2, "DIVIDEND", "10", "CONFIRMED", ins),
        (3, "WITHHOLDING", "1", "CONFIRMED", ins),
        (4, "DEPOSIT", "999", "REVERSED", None),
    ):
        CashEvent.objects.create(
            account=account, kind=kind, amount=D(amount), currency="USD", status=status,
            instrument=issuer, occurred_at=datetime(2026, 6, day, tzinfo=UTC),
        )  # fmt: skip
    flows = build_dashboard(user)["cash_flows"]["USD"]
    assert (flows["deposits"], flows["dividends"], flows["withholdings"], flows["net_dividends"]) == (
        "100.00",
        "10.00",
        "1.00",
        "9.00",
    )
    assert flows["by_issuer"] == [{"ticker": "AAA", "net": "9.00"}] and flows["to"].day == 3


@pytest.mark.django_db
def test_la_vista_del_reporte_incluye_los_depositos_y_dividendos_del_libro():
    from modules.portfolio.models import CashEvent

    user = get_user_model().objects.create_user("flujos", password="x")
    account = InvestmentAccount.objects.create(owner=user, name="GBM", broker="GBM_USA")
    other = InvestmentAccount.objects.create(
        owner=get_user_model().objects.create_user("ajena", password="x"), name="Otra", broker="GBM_USA"
    )
    for holder, amount in ((account, "100"), (other, "999")):
        CashEvent.objects.create(
            account=holder, kind="DEPOSIT", amount=D(amount), currency="USD", status="CONFIRMED",
            occurred_at=datetime(2026, 6, 1, tzinfo=UTC),
        )  # fmt: skip
    snapshot = PositionSnapshot.objects.create(
        account=account, as_of=datetime(2026, 6, 9, tzinfo=UTC), file_sha256="c" * 64
    )
    SnapshotLine.objects.create(snapshot=snapshot, ticker="AAA", quantity=D(1), market_price=D(10), raw=[])
    client = APIClient()
    client.force_login(user)
    data = client.get("/api/v1/portfolio/dashboard?source=report").json()
    assert data["report"] and data["cash_flows"]["USD"]["deposits"] == "100.00"
