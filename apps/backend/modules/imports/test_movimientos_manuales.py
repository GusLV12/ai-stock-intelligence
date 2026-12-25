"""Captura manual, reversa y split desde la API, y que nada se duplique (datos ficticios)."""

from datetime import date, datetime, timedelta
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from modules.accounts.models import InvestmentAccount
from modules.instruments.models import Instrument
from modules.portfolio.models import CashEvent, StockSplit, Transaction
from modules.portfolio.services import get_position
from modules.pricing.history_models import DailyClose

from .drivewealth_ledger import classify_events, collect_events
from .test_drivewealth_ledger import cash, conf, doc

NEW = "/api/v1/portfolio/movements/new"


@pytest.fixture
def account(db):
    user = get_user_model().objects.create_user("manual", password="x")
    return InvestmentAccount.objects.create(owner=user, name="GBM", broker="GBM_USA")


@pytest.fixture
def client(account):
    api = APIClient()
    api.force_authenticate(account.owner)
    return api


def post(client, account, **data):
    return client.post(NEW, {"account": account.id, **data}, format="json")


def buy(client, account, qty="2", price="10", day="2026-03-02", **extra):
    return post(client, account, type="BUY", ticker="AAA", quantity=qty, price=price, date=day, **extra)


def reverse(client, ref):
    return client.post(f"/api/v1/portfolio/movements/{ref}/reverse")


def position(account, ticker="AAA"):
    return get_position(account, Instrument.objects.get(name=ticker))


def test_capturar_compra_venta_y_efectivo(client, account):
    assert buy(client, account, fees="0.5").status_code == 201
    sale = post(client, account, type="SELL", ticker="aaa", quantity="1", price="12", date="2026-03-05")
    assert sale.status_code == 201
    assert post(client, account, type="DEPOSIT", amount="100", date="2026-03-01").status_code == 201
    assert (
        post(client, account, type="DIVIDEND", ticker="AAA", amount="1.5", date="2026-03-06").status_code
        == 201
    )
    assert position(account).quantity == 1
    assert set(Transaction.objects.values_list("origin", flat=True)) == {"MANUAL"}
    assert CashEvent.objects.count() == 2


def test_un_movimiento_identico_se_rechaza_salvo_que_se_pida(client, account):
    buy(client, account)
    again = buy(client, account)
    assert again.status_code == 400 and "Ya existe" in again.json()["detail"]
    assert Transaction.objects.count() == 1
    assert buy(client, account, allow_identical=True).status_code == 201
    assert Transaction.objects.count() == 2
    post(client, account, type="DEPOSIT", amount="100", date="2026-03-01")
    assert post(client, account, type="DEPOSIT", amount="100.00", date="2026-03-01").status_code == 400


@pytest.mark.parametrize(
    "data",
    [
        {"type": "SELL", "ticker": "ZZZ", "quantity": "1", "price": "1", "date": "2026-03-02"},
        {"type": "BUY", "ticker": "AAA", "quantity": "1", "date": "2026-03-02"},
        {"type": "BUY", "ticker": "AAA", "quantity": "-1", "price": "1", "date": "2026-03-02"},
        {"type": "BUY", "ticker": "AAA", "quantity": "1", "price": "1", "date": "2099-01-01"},
        {"type": "DEPOSIT", "ticker": "AAA", "amount": "1", "date": "2026-03-02"},
        {"type": "DIVIDEND", "amount": "1", "date": "2026-03-02"},
        {"type": "SPLIT", "ticker": "AAA", "date": "2026-03-02"},
    ],
)
def test_datos_invalidos_no_escriben_nada(client, account, data):
    assert post(client, account, **data).status_code == 400
    assert not Transaction.objects.exists() and not CashEvent.objects.exists()
    assert not Instrument.objects.filter(name="ZZZ").exists()


def test_revertir_y_no_tocar_lo_ajeno(client, account):
    ref = buy(client, account).json()["id"]
    stranger = APIClient()
    stranger.force_authenticate(get_user_model().objects.create_user("otro", password="x"))
    assert reverse(stranger, ref).status_code == 404
    assert (
        stranger.post(
            NEW,
            {"account": account.id, "type": "DEPOSIT", "amount": "1", "date": "2026-03-01"},
            format="json",
        ).status_code
        == 400
    )
    assert APIClient().post(f"/api/v1/portfolio/movements/{ref}/reverse").status_code in (401, 403)
    assert reverse(client, "X9").status_code == 404
    assert reverse(client, ref).status_code == 200
    assert position(account).quantity == 0
    assert reverse(client, ref).status_code == 400
    assert buy(client, account).status_code == 201  # lo revertido no cuenta como duplicado


def test_split_multiplica_titulos_sin_cambiar_el_costo_y_se_puede_revertir(client, account):
    buy(client, account, qty="3", price="100")
    post(client, account, type="SELL", ticker="AAA", quantity="1", price="120", date="2026-03-03")
    res = post(client, account, type="SPLIT", ticker="AAA", ratio="4", date="2026-03-10")
    assert res.status_code == 201
    pos = position(account)
    assert (pos.quantity, pos.cost_basis, pos.average_cost) == (D(8), D(200), D(25))
    assert pos.realized_pnl == D(20)
    old = buy(client, account, day="2026-03-04")
    assert old.status_code == 400 and "split" in old.json()["detail"]
    sale_ref = f"T{Transaction.objects.get(operation='SELL').id}"
    assert reverse(client, sale_ref).status_code == 400  # primero el split
    assert reverse(client, res.json()["id"]).status_code == 200
    assert (position(account).quantity, position(account).cost_basis) == (D(2), D(200))
    assert reverse(client, sale_ref).status_code == 200
    assert position(account).quantity == 3
    rows = client.get("/api/v1/portfolio/movements?type=SPLIT").json()["results"]
    assert [(r["type"], r["quantity"], r["status"]) for r in rows] == [("SPLIT", "4", "REVERSED")]


def test_despues_del_split_se_vende_sobre_los_titulos_nuevos(client, account):
    buy(client, account, qty="10", price="100")
    post(client, account, type="SPLIT", ticker="AAA", ratio="0.1", date="2026-03-10")  # split inverso 1:10
    assert position(account).quantity == 1
    ok = post(client, account, type="SELL", ticker="AAA", quantity="1", price="1100", date="2026-03-11")
    assert ok.status_code == 201 and position(account).realized_pnl == D(100)


def test_un_split_repetido_o_sin_titulos_se_rechaza(client, account):
    buy(client, account)
    post(client, account, type="SPLIT", ticker="AAA", ratio="2", date="2026-03-10")
    assert post(client, account, type="SPLIT", ticker="AAA", ratio="2", date="2026-03-10").status_code == 400
    assert StockSplit.objects.count() == 1


def test_un_pdf_no_duplica_lo_capturado_a_mano(client, account):
    buy(client, account, qty="1", price="10")
    post(client, account, type="DEPOSIT", amount="50", date="2026-03-02")
    day = date(2026, 3, 2).isoformat()
    docs = [
        doc(
            "c",
            "confirmation",
            [conf("BUY", "AAA", "1", "10", date=day), conf("BUY", "AAA", "1", "10", date=day)],
        ),
        doc("s", "statement", [cash("CDEP", "50", date=day)]),
    ]
    rows = classify_events(account, collect_events(docs))
    # Hay dos ejecuciones en el PDF y una capturada: una es duplicada y la otra se anexa.
    trades = sorted(r["status"] for r in rows if r["event"]["kind"] == "TRADE")
    assert trades == ["DUPLICATE", "VALID"]
    assert [r["status"] for r in rows if r["event"]["kind"] == "CASH"] == ["DUPLICATE"]
    assert datetime.now().year >= 2026


def closes(*rows, ticker="AAA"):
    """Cierres ficticios: (día, cierre, ajustado)."""
    ins = Instrument.objects.get(name=ticker)
    for day, close, adj in rows:
        DailyClose.objects.create(
            instrument=ins, date=day, close=D(close), adj_close=D(adj), currency="USD", provider="FAKE"
        )


@pytest.mark.parametrize(
    ("price", "far"),
    [("100", False), ("139", False), ("72", False), ("140", True), ("71", True), ("1000", True)],
)
def test_un_precio_lejano_al_cierre_pide_confirmarlo(client, account, price, far):
    buy(client, account, price="100")
    closes(("2026-03-03", "100", "100"))
    res = buy(client, account, price=price, day="2026-03-03")
    assert res.status_code == (400 if far else 201)
    assert Transaction.objects.count() == (1 if far else 2)
    if far:
        assert res.json()["code"] == "far_price"
        assert "03/03/2026: 100.00 USD" in str(res.json()["detail"])
        assert buy(client, account, price=price, day="2026-03-03", confirm_price=True).status_code == 201


def test_la_venta_tambien_se_revisa_y_confirmar_no_salta_el_duplicado(client, account):
    buy(client, account, price="100")
    closes(("2026-03-03", "100", "100"))
    sale = {"type": "SELL", "ticker": "AAA", "quantity": "1", "price": "1000", "date": "2026-03-03"}
    assert post(client, account, **sale).status_code == 400
    assert post(client, account, **sale, allow_identical=True).status_code == 400
    assert post(client, account, **sale, confirm_price=True).status_code == 201
    again = post(client, account, **sale, confirm_price=True)
    assert again.status_code == 400 and "Ya existe" in again.json()["detail"]


def test_sin_un_cierre_cercano_no_se_opina(client, account):
    buy(client, account, price="100")
    closes(("2026-03-03", "100", "100"))
    assert buy(client, account, price="1000", day="2026-03-02").status_code == 201  # el cierre es posterior
    assert buy(client, account, price="1000", day="2026-03-10").status_code == 400  # siete días antes
    assert buy(client, account, price="1000", day="2026-03-11").status_code == 201


def test_antes_de_un_split_valen_el_precio_de_entonces_y_el_ajustado(client, account):
    buy(client, account, price="100", day="2026-03-01")
    closes(("2026-03-02", "100", "25"), ("2026-03-03", "100", "25"), ("2026-03-04", "25", "25"))
    assert buy(client, account, price="100", day="2026-03-03").status_code == 201
    assert buy(client, account, price="25", day="2026-03-03").status_code == 201
    assert buy(client, account, price="100", day="2026-03-04").status_code == 400


def test_se_revisa_tambien_una_fecha_con_muchos_cierres_despues(client, account):
    buy(client, account, price="100", day="2025-01-02")
    first = date(2025, 1, 3)
    closes(*((str(first + timedelta(days=i)), "100", "100") for i in range(60)))
    assert buy(client, account, price="1000", day="2025-01-03").status_code == 400
    assert buy(client, account, price="101", day="2025-01-03").status_code == 201
