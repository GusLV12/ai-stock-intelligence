from datetime import UTC, datetime
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from django.db.models import ProtectedError

from modules.accounts.models import InvestmentAccount
from modules.instruments.models import Instrument, InstrumentIdentifier

from .models import CashEvent, LotDisposal, Transaction
from .performance import money_weighted_return
from .services import (
    LedgerError,
    get_position,
    ledger_cash,
    record_buy,
    record_cash_event,
    record_sell,
    reverse_cash_event,
    reverse_transaction,
)

T1 = datetime(2026, 1, 5, 15, tzinfo=UTC)
T2 = datetime(2026, 2, 5, 15, tzinfo=UTC)
T3 = datetime(2026, 3, 5, 15, tzinfo=UTC)
T4 = datetime(2026, 6, 5, 15, tzinfo=UTC)


@pytest.fixture
def account(db):
    user = get_user_model().objects.create_user("demo", password="x")
    return InvestmentAccount.objects.create(owner=user, name="GBM demo", broker="GBM_USA")


@pytest.fixture
def stock(db):
    return Instrument.objects.create(asset_class="STOCK", name="AAA", market="NASDAQ")


# --- efectivo --------------------------------------------------------------------------------


def test_dividendo_y_retencion_llevan_su_signo_y_emisora(account, stock):
    div = record_cash_event(
        account=account, kind="DIVIDEND", amount=D("2.00"), occurred_at=T1, instrument=stock
    )
    ret = record_cash_event(
        account=account, kind="WITHHOLDING", amount=D("0.60"), occurred_at=T1, instrument=stock
    )
    assert div.signed_amount == D("2.00") and ret.signed_amount == D("-0.60")


@pytest.mark.parametrize(
    "kwargs",
    [
        {"kind": "DIVIDEND", "amount": D(1)},  # sin emisora
        {"kind": "DEPOSIT", "amount": D(0)},
        {"kind": "DEPOSIT", "amount": D(-5)},
        {"kind": "OTRO", "amount": D(1)},
    ],
)
def test_efectivo_rechaza_datos_invalidos(account, kwargs):
    with pytest.raises(LedgerError):
        record_cash_event(account=account, occurred_at=T1, **kwargs)


def test_deposito_no_lleva_emisora(account, stock):
    with pytest.raises(LedgerError):
        record_cash_event(account=account, kind="DEPOSIT", amount=D(5), occurred_at=T1, instrument=stock)


def test_movimientos_de_efectivo_no_se_borran(account):
    ev = record_cash_event(account=account, kind="DEPOSIT", amount=D(5), occurred_at=T1)
    with pytest.raises(ProtectedError):
        ev.delete()
    with pytest.raises(ProtectedError):
        CashEvent.objects.all().delete()


def test_efectivo_del_libro_suma_depositos_compras_ventas_y_dividendos(account, stock):
    record_cash_event(account=account, kind="DEPOSIT", amount=D(1000), occurred_at=T1)
    record_buy(account=account, instrument=stock, quantity=D(2), price=D(100), fees=D("0.5"), executed_at=T1)
    record_sell(account=account, instrument=stock, quantity=D(1), price=D(120), fees=D("0.5"), executed_at=T2)
    record_cash_event(account=account, kind="DIVIDEND", amount=D(3), occurred_at=T2, instrument=stock)
    record_cash_event(account=account, kind="WITHHOLDING", amount=D("0.9"), occurred_at=T2, instrument=stock)
    # 1000 - 200.5 + 119.5 + 3 - 0.9
    assert ledger_cash(account) == {"amount": D("921.1"), "complete": True}


def test_efectivo_del_libro_no_es_completo_con_apertura_o_estimados(account, stock):
    record_buy(
        account=account, instrument=stock, quantity=D(1), price=D(10), executed_at=T1, origin="OPENING"
    )
    assert ledger_cash(account)["complete"] is False


def test_efectivo_ignora_movimientos_revertidos(account):
    ev = record_cash_event(account=account, kind="DEPOSIT", amount=D(50), occurred_at=T1)
    reverse_cash_event(ev)
    assert ledger_cash(account)["amount"] == 0
    with pytest.raises(LedgerError):
        reverse_cash_event(ev)


# --- reversas --------------------------------------------------------------------------------


def test_revertir_compra_sin_ventas_deja_la_posicion_en_cero(account, stock):
    tx = record_buy(account=account, instrument=stock, quantity=D(2), price=D(100), executed_at=T1)
    reverse_transaction(tx)
    tx.refresh_from_db()
    assert tx.status == "REVERSED" and tx.reversed_at is not None
    assert get_position(account, stock).quantity == 0


def test_no_se_revierte_compra_con_titulos_vendidos(account, stock):
    buy = record_buy(account=account, instrument=stock, quantity=D(2), price=D(100), executed_at=T1)
    record_sell(account=account, instrument=stock, quantity=D(1), price=D(120), executed_at=T2)
    with pytest.raises(LedgerError, match="ya se vendieron"):
        reverse_transaction(buy)


def test_revertir_venta_restaura_lotes_anula_la_ganancia_y_conserva_la_asignacion(account, stock):
    record_buy(account=account, instrument=stock, quantity=D(3), price=D(100), executed_at=T1)
    sale = record_sell(account=account, instrument=stock, quantity=D(2), price=D(130), executed_at=T2)
    assert get_position(account, stock).realized_pnl == D(60)
    reverse_transaction(sale)
    pos = get_position(account, stock)
    assert pos.quantity == 3 and pos.realized_pnl == 0
    (kept,) = LotDisposal.objects.all()
    assert (kept.sale_id, kept.quantity, kept.cost_basis) == (sale.pk, D(2), D(200))
    record_sell(account=account, instrument=stock, quantity=D(1), price=D(130), executed_at=T3)
    assert get_position(account, stock).realized_pnl == D(30)  # la revertida no se suma otra vez
    assert Transaction.objects.get(pk=sale.pk).status == "REVERSED"


def test_solo_se_revierte_la_ultima_venta_de_la_emisora(account, stock):
    record_buy(account=account, instrument=stock, quantity=D(5), price=D(100), executed_at=T1)
    first = record_sell(account=account, instrument=stock, quantity=D(1), price=D(110), executed_at=T2)
    second = record_sell(account=account, instrument=stock, quantity=D(1), price=D(120), executed_at=T3)
    with pytest.raises(LedgerError, match="ventas posteriores"):
        reverse_transaction(first)
    reverse_transaction(second)
    reverse_transaction(first)
    assert get_position(account, stock).quantity == 5


def test_revertir_dos_veces_falla(account, stock):
    tx = record_buy(account=account, instrument=stock, quantity=D(1), price=D(10), executed_at=T1)
    reverse_transaction(tx)
    with pytest.raises(LedgerError, match="ya fue revertido"):
        reverse_transaction(tx)


def test_tras_revertir_una_venta_se_puede_insertar_una_compra_anterior(account, stock):
    record_buy(account=account, instrument=stock, quantity=D(2), price=D(100), executed_at=T2)
    sale = record_sell(account=account, instrument=stock, quantity=D(1), price=D(110), executed_at=T3)
    with pytest.raises(LedgerError, match="ventas posteriores"):
        record_buy(account=account, instrument=stock, quantity=D(1), price=D(90), executed_at=T1)
    reverse_transaction(sale)
    record_buy(account=account, instrument=stock, quantity=D(1), price=D(90), executed_at=T1)
    assert get_position(account, stock).quantity == 3


# --- XIRR con dividendos ---------------------------------------------------------------------


def test_xirr_incluye_dividendos_y_retenciones(account, stock):
    record_buy(account=account, instrument=stock, quantity=D(1), price=D(100), executed_at=T1)
    sin = money_weighted_return([account.id], "USD", D(100), T4, True)
    record_cash_event(account=account, kind="DIVIDEND", amount=D(5), occurred_at=T2, instrument=stock)
    con = money_weighted_return([account.id], "USD", D(100), T4, True)
    assert float(sin["xirr_pct"]) == 0.0 or abs(float(sin["xirr_pct"])) < 0.01
    assert float(con["xirr_pct"]) > 5
    record_cash_event(account=account, kind="WITHHOLDING", amount=D(5), occurred_at=T2, instrument=stock)
    neto = money_weighted_return([account.id], "USD", D(100), T4, True)
    assert abs(float(neto["xirr_pct"])) < 0.01


def test_xirr_ignora_depositos_y_retiros(account, stock):
    record_buy(account=account, instrument=stock, quantity=D(1), price=D(100), executed_at=T1)
    antes = money_weighted_return([account.id], "USD", D(110), T4, True)
    record_cash_event(account=account, kind="DEPOSIT", amount=D(1000), occurred_at=T2)
    record_cash_event(account=account, kind="WITHDRAWAL", amount=D(300), occurred_at=T3)
    assert money_weighted_return([account.id], "USD", D(110), T4, True) == antes


def test_el_historial_de_ventas_oculta_las_revertidas(account, stock):
    from rest_framework.test import APIClient

    record_buy(account=account, instrument=stock, quantity=D(2), price=D(100), executed_at=T1)
    sale = record_sell(account=account, instrument=stock, quantity=D(1), price=D(120), executed_at=T2)
    client = APIClient()
    client.force_authenticate(account.owner)
    assert len(client.get("/api/v1/portfolio/sales").json()) == 1
    reverse_transaction(sale)
    assert client.get("/api/v1/portfolio/sales").json() == []


def test_movimientos_unifica_operaciones_y_efectivo_con_filtros(account, stock):
    from rest_framework.test import APIClient

    InstrumentIdentifier.objects.create(instrument=stock, kind="TICKER", value="AAA")
    record_buy(account=account, instrument=stock, quantity=D(2), price=D(100), fees=D("0.5"), executed_at=T1)
    record_buy(
        account=account, instrument=stock, quantity=D(1), price=D(90), executed_at=T2, origin="SNAPSHOT"
    )
    record_sell(account=account, instrument=stock, quantity=D(1), price=D(120), executed_at=T3)
    record_cash_event(account=account, kind="DEPOSIT", amount=D(500), occurred_at=T1)
    record_cash_event(account=account, kind="DIVIDEND", amount=D(3), occurred_at=T3, instrument=stock)
    client = APIClient()
    client.force_authenticate(account.owner)
    todo = client.get("/api/v1/portfolio/movements").json()
    assert todo["count"] == 5
    assert [r["type"] for r in todo["results"]][:2] in (["SELL", "DIVIDEND"], ["DIVIDEND", "SELL"])
    compra = next(r for r in todo["results"] if r["type"] == "BUY" and not r["estimated"])
    assert compra["amount"] == "-200.5" and compra["ticker"] == "AAA"
    assert any(r["estimated"] for r in todo["results"])
    assert client.get("/api/v1/portfolio/movements?type=DEPOSIT").json()["count"] == 1
    assert client.get("/api/v1/portfolio/movements?type=BUY").json()["count"] == 2
    assert client.get("/api/v1/portfolio/movements?ticker=aaa").json()["count"] == 4  # sin el depósito
    assert client.get("/api/v1/portfolio/movements?limit=2&offset=4").json()["results"].__len__() == 1
    assert client.get("/api/v1/portfolio/movements?type=XYZ").status_code == 400
    assert client.get("/api/v1/portfolio/movements?account=999").status_code == 404
    otro = APIClient()
    otro.force_authenticate(get_user_model().objects.create_user("otro", password="x"))
    assert otro.get("/api/v1/portfolio/movements").json()["count"] == 0
    assert otro.get(f"/api/v1/portfolio/movements?account={account.id}").status_code == 404


def test_movimientos_en_pesos_con_el_fix_de_su_dia(account, stock):
    """El FIX es el del día en México; en fin de semana vale el del viernes y, si falta un día hábil, no hay cifra."""
    from datetime import date

    from rest_framework.test import APIClient

    from modules.pricing.services import record_fx

    def at(day, hour=18):
        return datetime(2026, 7, day, hour, tzinfo=UTC)

    record_fx("USD", "MXN", D("18.5"), "BANXICO_FIX", at(9))  # jueves
    record_fx("USD", "MXN", D(19), "BANXICO_FIX", at(10))  # viernes
    record_fx("USD", "MXN", D(30), "YAHOO_UNOFFICIAL", at(14))  # otra fuente: no cuenta
    deposit = {"account": account, "kind": "DEPOSIT", "amount": D(100)}
    record_cash_event(**deposit, occurred_at=at(10, 3))  # todavía es jueves en México
    record_cash_event(**deposit, occurred_at=at(12))  # domingo
    record_cash_event(**deposit, occurred_at=at(14))  # martes: falta el lunes
    record_buy(
        account=account, instrument=stock, quantity=D(2), price=D(10), fees=D("0.05"), executed_at=at(10)
    )
    client = APIClient()
    client.force_authenticate(account.owner)
    rows = client.get("/api/v1/portfolio/movements").json()["results"]
    got = [(r["type"], r["fx_rate"], r["fx_date"], r["amount_mxn"]) for r in rows]
    assert got == [
        ("DEPOSIT", None, None, None),
        ("DEPOSIT", "19", str(date(2026, 7, 10)), "1900.00"),
        ("BUY", "19", "2026-07-10", "-380.95"),
        ("DEPOSIT", "18.5", "2026-07-09", "1850.00"),
    ]


def test_movimientos_muestra_las_reversas_con_su_estado(account, stock):
    from rest_framework.test import APIClient

    tx = record_buy(account=account, instrument=stock, quantity=D(1), price=D(10), executed_at=T1)
    reverse_transaction(tx)
    client = APIClient()
    client.force_authenticate(account.owner)
    (row,) = client.get("/api/v1/portfolio/movements").json()["results"]
    assert row["status"] == "REVERSED"
