"""Efectivo del libro contra los estados de cuenta (datos ficticios; el PDF se simula)."""

from datetime import UTC, date, datetime
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from modules.accounts.models import InvestmentAccount
from modules.instruments.models import Instrument, InstrumentIdentifier
from modules.portfolio.models import CashEvent, Transaction
from modules.portfolio.services import record_buy, record_cash_event

from . import statement_cash
from .drivewealth_ledger import SOURCE
from .models import ImportBatch, ImportRow, StatementCash
from .services import ImportError_
from .statement_cash import compare_cash, parse_cash, read_cash, save_statements

URL = "/api/v1/imports/statement-cash"


def page(
    month="June", opening="$0.00", closing="$0.00", deposits="$0.00", dividends="$0.00", withdrawals="$0.00"
):
    return [
        "Account Statement          Calle Falsa 123",
        f"{month} 01, 2026 - {month} 30, 2026        Ciudad",
        "Valuation Summary              This Period        This Year",
        f"Deposits                       {deposits}         $9,999.99",
        f"Dividend & Interest            {dividends}        $8.00",
        f"Withdrawals                    {withdrawals}      ($7.00)",
        "Asset Allocation Summary       Value Last Period  Value This Period",
        f"Cash & Cash Equivalents        {opening}          {closing}",
    ]


@pytest.fixture
def account(db):
    user = get_user_model().objects.create_user("efectivo", password="x")
    return InvestmentAccount.objects.create(owner=user, name="GBM", broker="GBM_USA")


@pytest.fixture
def stock(db):
    ins = Instrument.objects.create(asset_class="STOCK", name="AAA", quantity_scale=8)
    InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value="AAA")
    return ins


def at(month, day):
    return datetime(2026, month, day, 18, tzinfo=UTC)


def statement(account, month, opening, closing, deposits=0, dividends=0, withdrawals=0):
    return StatementCash.objects.create(
        account=account, period=date(2026, month, 1), opening=D(opening), closing=D(closing), deposits=D(deposits),
        dividends=D(dividends), withdrawals=D(withdrawals), file_sha256=str(month),
    )  # fmt: skip


def cash(account, kind, amount, when):
    record_cash_event(account=account, kind=kind, amount=D(amount), occurred_at=when, currency="USD")


def test_lee_importes_negativos_y_con_miles():
    data = parse_cash(
        page(opening="($421.35)", closing="$1,000.01", deposits="$2,915.20", withdrawals="($50.00)")
    )
    assert data == {
        "period": date(2026, 6, 1), "opening": D("-421.35"), "closing": D("1000.01"), "deposits": D("2915.20"),
        "dividends": D(0), "withdrawals": D("-50.00"),
    }  # fmt: skip


@pytest.mark.parametrize("missing", [1, 3, 5, 7])
def test_si_falta_un_dato_no_se_supone(missing):
    lines = page()
    del lines[missing]
    with pytest.raises(ImportError_):
        parse_cash(lines)


def test_un_archivo_que_no_es_pdf_se_rechaza():
    with pytest.raises(ImportError_):
        read_cash(b"no soy un pdf")


def test_un_mes_que_cuadra(account, stock):
    statement(account, 6, 0, "49.5", deposits=150)
    cash(account, "DEPOSIT", 150, at(6, 1))
    record_buy(
        account=account, instrument=stock, quantity=D(1), price=D(100), fees=D("0.5"), executed_at=at(6, 2)
    )
    row = compare_cash(account)["rows"][0]
    assert (row["status"], row["book"], row["difference"], row["parts"]) == ("ok", "49.50", "0.00", [])


def test_un_retiro_que_falta_se_ve_en_su_mes_y_no_en_el_siguiente(account):
    statement(account, 6, 0, 60, deposits=100, withdrawals=-40)
    statement(account, 7, 60, 90, deposits=30)
    cash(account, "DEPOSIT", 100, at(6, 1))
    cash(account, "DEPOSIT", 30, at(7, 1))
    data = compare_cash(account)
    july, june = data["rows"]
    assert (july["status"], june["status"], june["difference"]) == ("ok", "difference", "40.00")
    assert june["parts"] == [
        {"name": "Retiros", "statement": "-40.00", "book": "0.00", "difference": "40.00"}
    ]
    assert data["summary"] == {"ok": 1, "difference": 1, "not_evaluable": 0}


def test_dos_errores_que_se_compensan_no_pasan_por_buenos(account):
    statement(account, 6, 0, 100, deposits=100)
    cash(account, "DEPOSIT", 110, at(6, 1))
    cash(account, "WITHDRAWAL", 10, at(6, 2))
    row = compare_cash(account)["rows"][0]
    assert (row["difference"], row["status"]) == ("0.00", "difference")
    assert [p["name"] for p in row["parts"]] == ["Depósitos", "Retiros"]


def test_se_parte_del_cierre_anterior_y_no_del_inicio_impreso(account):
    statement(account, 6, 0, 1, deposits=1)
    statement(account, 7, 391, 1)  # imprime un inicio que aún no descuenta una compra de junio
    cash(account, "DEPOSIT", 1, at(6, 1))
    july = compare_cash(account)["rows"][0]
    assert (july["opening"], july["status"]) == ("1.00", "ok")


def test_faltan_meses_intermedios(account):
    statement(account, 3, 0, 0)
    statement(account, 6, 5, 5)
    data = compare_cash(account)
    assert data["missing"] == ["2026-04-01", "2026-05-01"]
    assert data["rows"][0]["opening"] == "5.00"  # sin el estado anterior, el inicio impreso


def test_un_mes_anterior_al_saldo_de_apertura_no_es_evaluable(account, stock):
    statement(account, 5, 0, 10, deposits=10)
    statement(account, 6, 10, 10)
    record_buy(
        account=account,
        instrument=stock,
        quantity=D(1),
        price=D(100),
        executed_at=at(5, 31),
        origin="OPENING",
    )
    june, may = compare_cash(account)["rows"]
    assert may["status"] == "not_evaluable" and "31/05/2026" in may["reason"] and "book" not in may
    assert june["status"] == "ok"  # el saldo de apertura no cuenta como compra


def test_avisa_de_estimados_y_de_operaciones_por_cargar(account, stock):
    statement(account, 6, 200, 0)
    record_buy(
        account=account,
        instrument=stock,
        quantity=D(1),
        price=D(100),
        executed_at=at(6, 3),
        origin="SNAPSHOT",
    )
    batch = ImportBatch.objects.create(account=account, source=SOURCE, file_sha256="z", status="CONFIRMED")
    event = {
        "kind": "TRADE", "reference": "DW-x", "trade_date": "2026-06-10", "operation": "BUY", "ticker": "BBB",
        "quantity": "2", "price": "49.9", "fees": "0.2",
    }  # fmt: skip
    for n in (2, 3):  # la misma operación leída en dos PDF cuenta una vez
        ImportRow.objects.create(batch=batch, row_number=n, raw={}, normalized=event, status="DISCREPANCY")
    row = compare_cash(account)["rows"][0]
    assert (row["status"], row["estimated"]) == ("difference", 1)
    assert row["pending"] == {
        "count": 1,
        "tickers": ["BBB"],
        "amount": "-100.00",
        "explains": True,
        "awaits": None,
    }


def test_dice_que_estado_se_espera_si_lo_estimado_junta_dos_meses(account, stock):
    statement(account, 6, 100, 0)
    InstrumentIdentifier.objects.update_or_create(instrument=stock, kind="TICKER", defaults={"value": "BBB"})
    batch = ImportBatch.objects.create(account=account, source=SOURCE, file_sha256="z", status="CONFIRMED")
    event = {
        "kind": "TRADE", "reference": "DW-x", "trade_date": "2026-06-10", "operation": "BUY", "ticker": "BBB",
        "quantity": "2", "price": "50", "fees": "0",
    }  # fmt: skip
    ImportRow.objects.create(batch=batch, row_number=1, raw={}, normalized=event, status="DISCREPANCY")
    assert compare_cash(account)["rows"][0]["pending"]["awaits"] is None
    for month in (8, 7):  # el primero posterior al mes es el que las cubre
        record_buy(
            account=account, instrument=stock, quantity=D(3), price=D(50), executed_at=at(month, 12), origin="SNAPSHOT"
        )  # fmt: skip
    pending = compare_cash(account)["rows"][0]["pending"]
    assert pending["awaits"] == "2026-07-01" and pending["explains"] is True


def test_guardar_repetir_y_corregir_un_estado(account, monkeypatch):
    pages = {b"a": page(closing="$5.00"), b"b": page(closing="$6.00")}

    def reader(content):
        if content not in pages:
            raise ImportError_("ilegible")
        return parse_cash(pages[content])

    monkeypatch.setattr(statement_cash, "read_cash", reader)
    results = [save_statements(account, [("x.pdf", c)])[0]["result"] for c in (b"a", b"a", b"b", b"zzz")]
    assert results == ["saved", "unchanged", "replaced", "error"]
    assert StatementCash.objects.get().closing == D(6)


def test_api_solo_compara_y_respeta_al_dueno(account, monkeypatch):
    monkeypatch.setattr(statement_cash, "read_cash", lambda content: parse_cash(page(closing="$5.00")))
    client = APIClient()
    assert client.get(URL, {"account": account.id}).status_code in (401, 403)
    client.force_authenticate(account.owner)
    r = client.post(
        URL, {"account": account.id, "files": [SimpleUploadedFile("Stmt.pdf", b"x")]}, format="multipart"
    )
    assert r.status_code == 200 and r.data["documents"][0]["result"] == "saved" and len(r.data["rows"]) == 1
    assert not Transaction.objects.exists() and not CashEvent.objects.exists()
    assert client.get(URL, {"account": account.id}).data["summary"]["difference"] == 1
    assert client.post(URL, {"account": account.id}, format="multipart").status_code == 400
    client.force_authenticate(get_user_model().objects.create_user("otra", password="x"))
    assert client.get(URL, {"account": account.id}).status_code == 400
