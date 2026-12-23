from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from modules.accounts.models import InvestmentAccount
from modules.instruments.models import Instrument, InstrumentIdentifier
from modules.portfolio.models import CashEvent, Transaction
from modules.portfolio.services import get_position, ledger_cash, record_buy

from .drivewealth_ledger import (
    _executed_at,
    classify_events,
    collect_events,
    preview_drivewealth_batch,
)
from .models import ImportBatch
from .services import ImportError_, confirm_import

OPENING_AT = datetime(2026, 11, 13, 23, 38, tzinfo=UTC)


def conf(op, ticker, qty, price, date="2026-11-20", time="10:15:00 AM", commission="0.00", net=None):
    qty, price = D(qty), D(price)
    principal = qty * price
    return {
        "trade_date": date, "settle_date": date, "execution_time": time, "currency": "USD", "operation": op,
        "ticker": ticker, "quantity": str(qty), "price": str(price), "commission": commission,
        "transaction_fee": "0.00", "other_fees_credits": "0.00", "principal_amount": str(principal),
        "net_amount": net or str(principal + D(commission)),
    }  # fmt: skip


def stmt(op, ticker, qty, price, amount, date="2026-11-20"):
    return {
        "trade_date": date, "settle_date": date, "currency": "USD", "operation": op, "ticker": ticker,
        "quantity": str(qty), "price": str(price), "amount": str(amount), "fees": None, "fee_estimate": None,
    }  # fmt: skip


def cash(op, amount, ticker=None, date="2026-08-07"):
    return {
        "trade_date": date, "settle_date": date, "currency": "USD", "operation": op, "ticker": ticker,
        "quantity": "0", "price": "0", "amount": str(amount), "fees": None, "fee_estimate": None,
    }  # fmt: skip


def doc(name, kind, rows):
    return {"name": name, "type": kind, "rows": rows}


@pytest.fixture
def account(db):
    user = get_user_model().objects.create_user("dw", password="x")
    return InvestmentAccount.objects.create(owner=user, name="GBM", broker="GBM_USA")


def instrument(ticker):
    ins = Instrument.objects.create(asset_class="STOCK", name=ticker, quantity_scale=8)
    InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value=ticker)
    return ins


def by_ref(rows):
    return {r["event"]["reference"]: r for r in rows}


# --- lectura y deduplicación -----------------------------------------------------------------


def test_hora_de_nueva_york_a_utc_con_horario_de_verano_e_invierno():
    verano, _ = _executed_at("2026-07-15", "9:30:02 AM")
    invierno, _ = _executed_at("2026-01-15", "9:30:02 AM")
    assert verano.hour == 13 and invierno.hour == 14
    sin_hora, inferida = _executed_at("2026-01-15", None)
    assert inferida and sin_hora.hour == 17


def test_confirmacion_y_estado_de_la_misma_operacion_se_anexan_una_vez_con_la_comision_de_la_confirmacion():
    c = doc("c.pdf", "confirmation", [conf("BUY", "AAA", "0.5", "100", commission="0.50")])
    s = doc("s.pdf", "statement", [stmt("BUY", "AAA", "0.5", "100", "-50.50")])
    events = collect_events([s, c])
    assert len(events) == 1
    assert events[0]["source"] == "confirmation" and events[0]["fees"] == "0.5000000000"


def test_estado_sin_confirmacion_deriva_la_comision_del_importe():
    compra = collect_events([doc("s", "statement", [stmt("BUY", "AAA", "0.5", "100", "-50.43")])])[0]
    venta = collect_events([doc("s", "statement", [stmt("SELL", "AAA", "0.5", "100", "49.60")])])[0]
    assert D(compra["fees"]) == D("0.43") and D(venta["fees"]) == D("0.40")
    sin_costo = collect_events([doc("s", "statement", [stmt("BUY", "AAA", "1", "100", "-99.99")])])[0]
    assert D(sin_costo["fees"]) == 0  # nunca negativa


def test_ejecuciones_identicas_en_un_documento_son_distintas_y_cada_una_tiene_su_referencia():
    rows = [conf("SELL", "IDN", "1", "20.00", time="10:00:00 AM") for _ in range(3)]
    events = collect_events([doc("c.pdf", "confirmation", rows)])
    assert len(events) == 3 and len({e["reference"] for e in events}) == 3


def test_el_mismo_evento_en_dos_pdf_no_se_cuenta_dos_veces_pero_las_repeticiones_internas_si():
    one = doc("a.pdf", "confirmation", [conf("BUY", "AAA", "1", "10")])
    again = doc("b.pdf", "confirmation", [conf("BUY", "AAA", "1", "10")])
    assert len(collect_events([one, again])) == 1
    two = doc("c.pdf", "confirmation", [conf("BUY", "AAA", "1", "10"), conf("BUY", "AAA", "1", "10")])
    assert len(collect_events([one, two])) == 2


def test_la_referencia_no_depende_del_documento_de_origen():
    c = collect_events([doc("c", "confirmation", [conf("BUY", "AAA", "0.5", "100", commission="0.5")])])[0]
    s = collect_events([doc("s", "statement", [stmt("BUY", "AAA", "0.5", "100", "50.50")])])[0]
    assert c["reference"] == s["reference"]


# --- clasificación contra el libro -----------------------------------------------------------


def test_lo_anterior_a_la_apertura_queda_cubierto_y_lo_posterior_es_valido(account):
    ins = instrument("AAA")
    record_buy(
        account=account, instrument=ins, quantity=D(2), price=D(100), executed_at=OPENING_AT, origin="OPENING"
    )
    events = collect_events([doc("c", "confirmation", [
        conf("BUY", "AAA", "1", "90", date="2026-10-01"),
        conf("BUY", "AAA", "1", "95", date="2026-12-01"),
    ])])  # fmt: skip
    rows = classify_events(account, events)
    assert [r["status"] for r in rows] == ["COVERED", "VALID"]
    assert "apertura" in rows[0]["errors"][0]


def test_referencia_ya_registrada_es_duplicada(account):
    ins = instrument("AAA")
    ev = collect_events([doc("c", "confirmation", [conf("BUY", "AAA", "1", "90")])])[0]
    record_buy(
        account=account, instrument=ins, quantity=D(1), price=D(90),
        executed_at=datetime.fromisoformat(ev["executed_at"]), broker_reference=ev["reference"],
    )  # fmt: skip
    assert classify_events(account, [ev])[0]["status"] == "DUPLICATE"


def test_emisora_ajena_al_libro_con_historial_cerrado_se_anexa_y_con_historial_incompleto_no(account):
    instrument("ANCLA")
    record_buy(account=account, instrument=Instrument.objects.get(name="ANCLA"), quantity=D(1), price=D(1),
               executed_at=OPENING_AT, origin="OPENING")  # fmt: skip
    cerrado = [
        conf("BUY", "ZZZ", "2", "10", date="2026-03-01"),
        conf("SELL", "ZZZ", "2", "12", date="2026-04-01"),
    ]
    incompleto = [conf("SELL", "YYY", "1", "12", date="2026-04-01")]
    rows = classify_events(account, collect_events([doc("c", "confirmation", cerrado + incompleto)]))
    estado = {r["event"]["ticker"]: r["status"] for r in rows}
    assert estado == {"ZZZ": "VALID", "YYY": "COVERED"}


# --- confirmación ----------------------------------------------------------------------------


def run(account, docs, name="lote"):
    """Crea el lote con documentos ficticios (sin PDF) y lo confirma."""
    import modules.imports.drivewealth_ledger as mod

    rows = classify_events(account, collect_events(docs))
    batch = ImportBatch.objects.create(
        account=account, source=mod.SOURCE, filename=name, file_sha256=name * 8
    )
    for i, r in enumerate(rows, start=2):
        batch.rows.create(
            row_number=i, raw=r["event"], normalized={**r["event"], "replaces": r["replaces"]},
            status=r["status"], errors=r["errors"],
        )  # fmt: skip
    return batch


def test_confirmar_anexa_compras_ventas_dividendos_y_depositos(account):
    docs = [
        doc("s", "statement", [
            stmt("BUY", "AAA", "2", "100", "-200.50", date="2026-11-18"),
            stmt("SELL", "AAA", "1", "110", "109.60", date="2026-11-19"),
            cash("CDEP", "300", date="2026-11-17"),
            cash("DIV", "2.00", "AAA", date="2026-11-19"),
            cash("DIVNRA", "0.60", "AAA", date="2026-11-19"),
        ])
    ]  # fmt: skip
    result = confirm_import(run(account, docs))
    assert result["created"] == 2 and result["cash_events"] == 3
    ins = Instrument.objects.get(name="AAA")  # se crea la emisora que no existía
    assert ins.quantity_scale == 8 and get_position(account, ins).quantity == 1
    kinds = {e.kind: e.signed_amount for e in CashEvent.objects.all()}
    assert kinds == {"DEPOSIT": D(300), "DIVIDEND": D(2), "WITHHOLDING": D("-0.60")}
    assert all(
        t.origin == "IMPORT" and t.broker_reference.startswith("DW-") for t in Transaction.objects.all()
    )
    # 300 - 200.50 + 109.60 + 2 - 0.60
    assert ledger_cash(account) == {"amount": D("210.50"), "complete": True}


def test_el_efectivo_del_libro_refleja_lo_anexado(account):
    docs = [doc("s", "statement", [
        stmt("BUY", "AAA", "2", "100", "-200.50", date="2026-11-18"),
        cash("CDEP", "300", date="2026-11-17"),
    ])]  # fmt: skip
    confirm_import(run(account, docs))
    assert ledger_cash(account) == {"amount": D("99.50"), "complete": True}


def test_un_retiro_se_anexa_y_resta_del_efectivo(account):
    docs = [doc("s", "statement", [
        cash("CDEP", "300", date="2026-11-17"),
        cash("CSD", "-120.25", date="2026-11-18"),
    ])]  # fmt: skip
    assert confirm_import(run(account, docs))["cash_events"] == 2
    event = CashEvent.objects.get(kind="WITHDRAWAL")
    assert event.amount == D("120.25") and event.instrument is None
    assert ledger_cash(account) == {"amount": D("179.75"), "complete": True}


def test_reanexar_los_mismos_eventos_no_duplica(account):
    docs = [doc("s", "statement", [stmt("BUY", "AAA", "2", "100", "-200.50", date="2026-11-18")])]
    confirm_import(run(account, docs, name="uno"))
    segundo = run(account, docs, name="dos")
    assert [r.status for r in segundo.rows.all()] == ["DUPLICATE"]
    result = confirm_import(segundo)
    assert result["created"] == 0 and result["skipped_duplicates"] == 1
    assert Transaction.objects.count() == 1


def test_un_lote_confirmado_no_se_confirma_dos_veces(account):
    batch = run(account, [doc("s", "statement", [stmt("BUY", "AAA", "1", "10", "-10")])])
    confirm_import(batch)
    with pytest.raises(ImportError_, match="ya fue confirmado"):
        confirm_import(batch)


def test_una_operacion_imposible_queda_pendiente_y_lo_demas_se_anexa(account):
    docs = [doc("s", "statement", [
        cash("CDEP", "50", date="2026-11-17"),
        stmt("BUY", "AAA", "1", "10", "-10", date="2026-11-18"),
        stmt("SELL", "AAA", "5", "10", "50", date="2026-11-19"),  # vende de más
    ])]  # fmt: skip
    batch = run(account, docs)
    result = confirm_import(batch)
    assert (result["created"], result["cash_events"], result["discrepancies"]) == (1, 1, 1)
    assert not Transaction.objects.filter(operation="SELL").exists()
    assert batch.rows.get(status="DISCREPANCY").errors[0].startswith("Vende")


def test_dividendo_de_una_emisora_vendida_se_anexa_aunque_la_operacion_este_cubierta(account):
    ins = instrument("AAA")
    record_buy(
        account=account, instrument=ins, quantity=D(2), price=D(100), executed_at=OPENING_AT, origin="OPENING"
    )
    docs = [doc("s", "statement", [
        stmt("BUY", "AAA", "1", "90", "-90", date="2026-10-01"),
        cash("DIV", "1.50", "AAA", date="2026-10-02"),
    ])]  # fmt: skip
    result = confirm_import(run(account, docs))
    assert result == {
        "created": 0,
        "cash_events": 1,
        "replaced": 0,
        "covered": 1,
        "linked": 0,
        "skipped_duplicates": 0,
        "discrepancies": 0,
    }
    assert get_position(account, ins).quantity == 2  # la compra cubierta no duplicó la posición


# --- reemplazo de movimientos estimados ------------------------------------------------------


def estimated_buy(account, ins, qty, when):
    return record_buy(
        account=account, instrument=ins, quantity=D(qty), price=D(100), executed_at=when,
        origin="SNAPSHOT", broker_reference="SNAPSHOT-1-AAA",
    )  # fmt: skip


def test_los_pdf_reemplazan_el_movimiento_estimado_cuando_concilian(account):
    ins = instrument("AAA")
    record_buy(
        account=account, instrument=ins, quantity=D(2), price=D(100), executed_at=OPENING_AT, origin="OPENING"
    )
    est = estimated_buy(account, ins, "1.5", OPENING_AT + timedelta(days=15))
    docs = [doc("c", "confirmation", [
        conf("BUY", "AAA", "1", "104", date="2026-11-18", commission="0.50"),
        conf("BUY", "AAA", "0.5", "106", date="2026-11-25"),
    ])]  # fmt: skip
    rows = classify_events(account, collect_events(docs))
    assert [r["status"] for r in rows] == ["VALID", "VALID"] and rows[0]["replaces"] == [est.id]
    result = confirm_import(run(account, docs))
    assert result["replaced"] == 1 and result["created"] == 2
    est.refresh_from_db()
    assert est.status == "REVERSED"
    pos = get_position(account, ins)
    assert pos.quantity == D("3.5")
    assert Transaction.objects.filter(origin="IMPORT").count() == 2


def test_si_los_pdf_no_concilian_con_lo_estimado_queda_pendiente_y_no_se_toca_nada(account):
    ins = instrument("AAA")
    record_buy(
        account=account, instrument=ins, quantity=D(2), price=D(100), executed_at=OPENING_AT, origin="OPENING"
    )
    est = estimated_buy(account, ins, "1.5", OPENING_AT + timedelta(days=15))
    docs = [
        doc("c", "confirmation", [conf("BUY", "AAA", "1", "104", date="2026-11-18")])
    ]  # falta medio título
    rows = classify_events(account, collect_events(docs))
    assert rows[0]["status"] == "DISCREPANCY" and "No concilia" in rows[0]["errors"][0]
    confirm_import(run(account, docs))
    est.refresh_from_db()
    assert est.status == "CONFIRMED" and get_position(account, ins).quantity == D("3.5")


def test_el_reemplazo_de_una_venta_estimada_restaura_lotes_y_registra_la_real(account):
    ins = instrument("AAA")
    record_buy(
        account=account, instrument=ins, quantity=D(3), price=D(100), executed_at=OPENING_AT, origin="OPENING"
    )
    from modules.portfolio.services import record_sell

    est = record_sell(
        account=account, instrument=ins, quantity=D(2), price=D(110),
        executed_at=OPENING_AT + timedelta(days=15), origin="SNAPSHOT",
    )  # fmt: skip
    docs = [doc("c", "confirmation", [conf("SELL", "AAA", "2", "121", date="2026-11-20", commission="1.00")])]
    confirm_import(run(account, docs))
    est.refresh_from_db()
    assert est.status == "REVERSED"
    pos = get_position(account, ins)
    assert pos.quantity == 1 and pos.realized_pnl == D(2) * D(121) - D(1) - D(200)


# --- API -------------------------------------------------------------------------------------


def test_api_vista_previa_y_confirmacion_de_pdf(account, monkeypatch):
    import modules.imports.drivewealth_ledger as mod

    def fake(content):
        if content == b"estado":
            return {"document_type": "statement", "rows": [
                stmt("BUY", "AAA", "1", "10", "-10.05"), cash("CDEP", "20")], "warnings": []}  # fmt: skip
        from modules.imports.services import ImportError_ as Err

        raise Err("No es un PDF de DriveWealth.")

    monkeypatch.setattr(mod, "preview_drivewealth", fake)
    client = APIClient()
    client.force_authenticate(account.owner)
    from django.core.files.uploadedfile import SimpleUploadedFile

    res = client.post(
        "/api/v1/imports/drivewealth",
        {"account": account.id, "files": [
            SimpleUploadedFile("estado.pdf", b"estado"), SimpleUploadedFile("otro.pdf", b"basura")]},
        format="multipart",
    )  # fmt: skip
    assert res.status_code == 201
    body = res.json()
    assert body["summary"] == {"VALID": 2}
    assert [d.get("error") for d in body["documents"]] == [None, "No es un PDF de DriveWealth."]
    assert not Transaction.objects.exists()  # la vista previa no escribe en el libro

    ok = client.post(f"/api/v1/imports/{body['id']}/confirm")
    assert (
        ok.status_code == 200
        and ok.json()["result"]["created"] == 1
        and ok.json()["result"]["cash_events"] == 1
    )
    again = client.post(f"/api/v1/imports/{body['id']}/confirm")
    assert again.status_code == 400

    repeat = client.post(
        "/api/v1/imports/drivewealth",
        {"account": account.id, "files": [SimpleUploadedFile("estado.pdf", b"estado")]},
        format="multipart",
    )  # fmt: skip
    assert repeat.status_code == 400 and "ya fue anexado" in repeat.json()["detail"]


def test_api_rechaza_cuenta_ajena_archivos_ilegibles_y_cuentas_que_no_son_gbm(account, monkeypatch):
    from django.core.files.uploadedfile import SimpleUploadedFile

    import modules.imports.drivewealth_ledger as mod

    def nope(content):
        raise ImportError_("No es un PDF.")

    monkeypatch.setattr(mod, "preview_drivewealth", nope)
    client = APIClient()
    client.force_authenticate(account.owner)
    archivo = {"files": [SimpleUploadedFile("x.pdf", b"x")]}
    assert (
        client.post(
            "/api/v1/imports/drivewealth", {"account": account.id, **archivo}, format="multipart"
        ).status_code
        == 400
    )
    otro = APIClient()
    otro.force_authenticate(get_user_model().objects.create_user("otro", password="x"))
    assert (
        otro.post(
            "/api/v1/imports/drivewealth",
            {"account": account.id, "files": [SimpleUploadedFile("x.pdf", b"x")]},
            format="multipart",
        ).status_code
        == 400
    )
    paper = InvestmentAccount.objects.create(owner=account.owner, name="Paper", broker="PAPER")
    with pytest.raises(ImportError_, match="GBM"):
        preview_drivewealth_batch(paper, [("x.pdf", b"x")])
