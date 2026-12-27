from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from modules.accounts.models import InvestmentAccount
from modules.imports.models import PositionSnapshot, SnapshotLine
from modules.instruments.models import Instrument, InstrumentIdentifier
from modules.portfolio.models import CashEvent
from modules.portfolio.services import record_buy
from modules.portfolio.tax_years import mark
from modules.pricing.history_models import DailyClose
from modules.pricing.services import record_fx, record_price
from modules.technical.models import PriceAlert

from .attention import attention
from .models import PortfolioPolicy

NOW = datetime(2026, 6, 10, 18, tzinfo=UTC)  # miércoles
OLD = datetime(2026, 1, 5, 18, tzinfo=UTC)


@pytest.fixture
def account(db):
    user = get_user_model().objects.create_user("ana", password="x")
    return InvestmentAccount.objects.create(owner=user, name="GBM", broker="GBM_USA")


def stock(ticker, price=None, before=None):
    ins = Instrument.objects.create(asset_class="STOCK", name=ticker, quantity_scale=8, currency="USD")
    InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value=ticker)
    if price:
        record_price(ins, D(price), "MANUAL", NOW)
    if before:
        DailyClose.objects.create(
            instrument=ins,
            date=date(2026, 6, 9),
            close=D(before),
            currency="USD",
            provider="YAHOO_UNOFFICIAL",
        )
    return ins


def buy(account, ins, quantity=10, price=100, when=OLD):
    record_buy(account=account, instrument=ins, quantity=D(quantity), price=D(price), executed_at=when)


def report(account, as_of, **quantities):
    snap = PositionSnapshot.objects.create(
        account=account, file_sha256=f"{as_of:%d%H}".ljust(64, "a"), as_of=as_of, cash_amount=D(0)
    )
    for ticker, quantity in quantities.items():
        SnapshotLine.objects.create(
            snapshot=snap,
            ticker=ticker,
            quantity=D(quantity),
            average_cost=D(100),
            market_price=D(100),
            raw={},
        )
    return snap


def kinds(account, now=NOW):
    return [i["kind"] for i in attention(account.owner, now)["items"]]


def test_sin_nada_que_revisar_no_inventa_avisos(account):
    buy(account, stock("AAA", 101, 100))
    assert kinds(account) == []


def test_una_alerta_que_se_cumple_se_avisa_sin_marcarla(account):
    ins = stock("AAA", 101, 100)
    alert = PriceAlert.objects.create(
        user=account.owner, instrument=ins, kind="PRICE_ABOVE", threshold=D(90), note="revisar"
    )
    PriceAlert.objects.create(user=account.owner, instrument=ins, kind="PRICE_BELOW", threshold=D(50))
    (item,) = attention(account.owner, NOW)["items"]
    assert item["title"] == "AAA en 101" and "sobre tu alerta de 90" in item["text"]
    assert item["triggered_at"] is None
    alert.refresh_from_db()
    assert alert.active and alert.triggered_at is None and alert.triggered_detail == {}


@pytest.mark.parametrize(("days", "shown"), [(6, True), (8, False)])
def test_una_alerta_cumplida_se_muestra_siete_dias(account, days, shown):
    detail = {"price": "101", "provider": "MANUAL", "age_hours": 1.0, "threshold": "90", "stale": False}
    PriceAlert.objects.create(
        user=account.owner, instrument=stock("AAA"), kind="PRICE_ABOVE", threshold=D(90), active=False,
        triggered_at=NOW - timedelta(days=days), triggered_detail=detail,
    )  # fmt: skip
    assert kinds(account) == (["alert"] if shown else [])


def test_limite_de_la_politica_superado(account):
    buy(account, stock("AAA", 100, 100))
    PortfolioPolicy.objects.create(user=account.owner, max_position_pct=D(60))
    (item,) = attention(account.owner, NOW)["items"]
    assert (item["kind"], item["type"], item["subject"]) == ("policy", "position", "AAA")
    assert item["weight_pct"] == 100 and item["limit_pct"] == 60


def test_movimiento_fuerte_solo_si_es_reciente_y_llega_al_minimo(account):
    buy(account, stock("AAA", 105, 100))
    buy(account, stock("BBB", 93, 100))
    buy(account, stock("CCC", D("104.9"), 100))
    items = attention(account.owner, NOW)["items"]
    assert [(i["ticker"], i["pct"], i["change"]) for i in items] == [("BBB", -7, -70), ("AAA", 5, 50)]
    assert items[0]["date"] == date(2026, 6, 10)
    assert kinds(account, NOW + timedelta(days=5)) == []


def test_titulos_distintos_entre_el_reporte_y_el_libro(account):
    for ticker in ("AAA", "BBB", "CCC"):
        buy(account, stock(ticker, 100, 100))
    snap = report(account, NOW - timedelta(days=1), AAA="10.5", BBB=10, CCC=12)
    # CCC se compró después del reporte: esa diferencia es normal.
    buy(account, Instrument.objects.get(name="CCC"), 1, 100, NOW)
    (item,) = attention(account.owner, NOW)["items"]
    assert item["kind"] == "difference" and item["as_of"] == snap.as_of
    assert item["rows"] == [{"ticker": "AAA", "quantity_diff": D("0.5")}]


def test_sin_libro_no_hay_diferencias_que_revisar(account):
    stock("AAA", 100, 100)
    report(account, NOW - timedelta(days=1), AAA=10)
    assert kinds(account) == []


@pytest.mark.parametrize(("day", "shown"), [(6, False), (7, True), (17, True), (18, False)])
def test_el_impuesto_de_dividendos_se_avisa_diez_dias_antes(account, day, shown):
    ins = stock("AAA")
    # Cobro del 14 de mayo (FIX del 12).
    record_fx("USD", "MXN", D(20), "BANXICO_FIX", datetime(2026, 5, 12, 18, tzinfo=UTC))
    CashEvent.objects.create(
        account=account, instrument=ins, kind="DIVIDEND", amount=D(10), currency="USD",
        occurred_at=datetime(2026, 5, 14, 18, tzinfo=UTC),
    )  # fmt: skip
    items = attention(account.owner, datetime(2026, 6, day, 18, tzinfo=UTC))["items"]
    assert [i["kind"] for i in items] == (["dividend_tax"] if shown else [])
    if shown:
        assert (items[0]["due"], items[0]["tax_mxn"]) == (date(2026, 6, 17), D("20.00"))


def test_cierre_del_ano_solo_a_fin_de_diciembre_y_con_ganancias(account, monkeypatch):
    found = {"sold": {"shares_mxn": D(500)}, "losing": {"count": 2, "losses_mxn": D(-300)}}
    monkeypatch.setattr("modules.intelligence.attention.year_end", lambda user, today: found)
    december = datetime(2026, 12, 20, 18, tzinfo=UTC)
    (item,) = attention(account.owner, december)["items"]
    assert (item["year"], item["gained_mxn"], item["losses_mxn"], item["count"]) == (2026, 500, -300, 2)
    assert kinds(account, december.replace(day=14)) == [] and kinds(account) == []
    for sold, losing in (
        (None, {"count": 2, "losses_mxn": D(-300)}),
        (D(500), {"count": 0, "losses_mxn": D(0)}),
        (D(500), {"count": None, "losses_mxn": None}),
    ):
        found |= {"sold": {"shares_mxn": sold}, "losing": losing}
        assert kinds(account, december) == []


def test_api_con_sesion_y_solo_lo_propio(account):
    ins = stock("AAA", 101, 100)
    PriceAlert.objects.create(user=account.owner, instrument=ins, kind="PRICE_ABOVE", threshold=D(90))
    client = APIClient()
    assert client.get("/api/v1/portfolio/attention").status_code in (401, 403)
    client.force_authenticate(get_user_model().objects.create_user("otra", password="x"))
    assert client.get("/api/v1/portfolio/attention").json()["items"] == []
    client.force_authenticate(account.owner)
    assert [i["kind"] for i in client.get("/api/v1/portfolio/attention").json()["items"]][:1] == ["alert"]


def test_avisa_al_cumplirse_el_plazo_para_revisar_la_politica(account):
    policy = PortfolioPolicy.objects.create(user=account.owner, name="P", review_months=3)

    def at(day):
        PortfolioPolicy.objects.filter(pk=policy.pk).update(created_at=day)
        return [i for i in attention(account.owner, NOW)["items"] if i["kind"] == "policy_review"]

    assert at(datetime(2026, 3, 11, 18, tzinfo=UTC)) == []  # faltan un día
    assert at(datetime(2026, 3, 10, 18, tzinfo=UTC)) == [
        {"kind": "policy_review", "since": date(2026, 3, 10), "months": 3}
    ]
    PortfolioPolicy.objects.create(user=account.owner, name="P2")  # otra versión, sin plazo
    assert at(datetime(2026, 1, 1, tzinfo=UTC)) == []


def test_los_ejercicios_declarados_se_vigilan_y_en_abril_se_recuerda_el_que_falta(account):
    april = datetime(2027, 4, 5, 18, tzinfo=UTC)
    assert kinds(account, april) == []  # sin ventas ni dividendos no hay nada que recordar
    record_fx("USD", "MXN", D(20), "BANXICO_FIX", datetime(2026, 5, 11, 18, tzinfo=UTC))

    def dividend():
        CashEvent.objects.create(
            account=account, kind="DIVIDEND", amount=D(10), currency="USD", occurred_at=datetime(2026, 5, 13, 18, tzinfo=UTC)
        )  # fmt: skip

    dividend()
    [item] = attention(account.owner, april)["items"]
    assert (item["kind"], item["year"]) == ("tax_return", 2026)
    assert kinds(account, april + timedelta(days=30)) == []
    mark(account.owner, 2026, True, april.date())
    assert kinds(account, april) == []
    dividend()
    assert kinds(account, april) == ["tax_year_changed"]
