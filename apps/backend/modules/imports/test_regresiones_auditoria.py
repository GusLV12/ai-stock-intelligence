"""Regresiones de los fallos reproducidos en la auditoría (docs/qa/cambios-propuestos.md). Datos ficticios."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pytest

from modules.instruments.models import Instrument
from modules.portfolio.models import Transaction
from modules.portfolio.services import get_position, record_buy

from .drivewealth_ledger import collect_events
from .services import ImportError_, confirm_import
from .test_drivewealth_ledger import (
    OPENING_AT,
    account,  # noqa: F401 - fixture
    cash,
    conf,
    doc,
    estimated_buy,
    instrument,
    run,
    stmt,
)


def opening(owner, ins, qty, when=OPENING_AT):
    return record_buy(
        account=owner, instrument=ins, quantity=D(qty), price=D(10), executed_at=when, origin="OPENING"
    )


def fake_reader(monkeypatch, rows):
    import modules.imports.drivewealth_ledger as mod

    monkeypatch.setattr(
        mod, "preview_drivewealth", lambda c: {"document_type": "confirmation", "rows": rows, "warnings": []}
    )
    return mod


def test_a1_apertura_posterior_a_la_vista_previa_no_duplica(account, monkeypatch):  # noqa: F811
    mod = fake_reader(monkeypatch, [conf("BUY", "AAA", "1", "10", date="2026-12-01")])
    ins = instrument("AAA")
    batch, _ = mod.preview_drivewealth_batch(account, [("x.pdf", b"x")])
    opening(account, ins, 5, datetime(2026, 12, 3, tzinfo=UTC))
    with pytest.raises(ImportError_, match="cambió desde la vista previa"):
        confirm_import(batch)
    assert [r.status for r in batch.rows.all()] == ["COVERED"]
    confirm_import(batch)
    assert get_position(account, ins).quantity == 5


def test_a2_el_pdf_de_un_periodo_reemplaza_solo_ese_periodo(account):  # noqa: F811
    ins = instrument("AAA")
    opening(account, ins, 2)
    first = estimated_buy(account, ins, "1", OPENING_AT + timedelta(days=5))
    second = estimated_buy(account, ins, "3", OPENING_AT + timedelta(days=20))
    day = (OPENING_AT + timedelta(days=3)).strftime("%Y-%m-%d")
    confirm_import(run(account, [doc("c", "confirmation", [conf("BUY", "AAA", "1", "10", date=day)])]))
    first.refresh_from_db()
    second.refresh_from_db()
    assert (first.status, second.status) == ("REVERSED", "CONFIRMED")
    assert get_position(account, ins).quantity == 6


def test_a2_lo_que_no_concilia_queda_pendiente_y_se_puede_volver_a_cargar(account, monkeypatch):  # noqa: F811
    mod = fake_reader(monkeypatch, [conf("BUY", "AAA", "1", "10", date="2026-11-18")])
    ins = instrument("AAA")
    opening(account, ins, 2)
    estimated_buy(account, ins, "3", OPENING_AT + timedelta(days=20))
    batch, _ = mod.preview_drivewealth_batch(account, [("x.pdf", b"x")])
    assert confirm_import(batch)["discrepancies"] == 1
    again, _ = mod.preview_drivewealth_batch(account, [("x.pdf", b"x")])
    assert again.id != batch.id and [r.status for r in again.rows.all()] == ["DISCREPANCY"]


def test_dos_meses_de_un_mismo_periodo_se_suben_juntos_aunque_uno_ya_se_cargara(account):  # noqa: F811
    aaa, bbb = instrument("AAA"), instrument("BBB")
    opening(account, aaa, 2)
    end = datetime(2026, 12, 12, 20, tzinfo=UTC)
    estimated_buy(account, aaa, "3", end)  # se compró en los dos meses
    estimated_buy(account, bbb, "4", end)  # solo en noviembre
    nov = doc("nov", "statement", [stmt("BUY", "AAA", "1", "10", "10", date="2026-11-24"),
                                   stmt("BUY", "BBB", "4", "10", "40", date="2026-11-24")])  # fmt: skip
    dic = doc("dic", "statement", [stmt("BUY", "AAA", "2", "11", "22", date="2026-12-03")])

    solo_nov = run(account, [nov])
    aviso = solo_nov.rows.get(status="DISCREPANCY")
    assert aviso.normalized["ticker"] == "AAA" and "también los que ya cargaste" in aviso.errors[0]
    assert confirm_import(solo_nov)["replaced"] == 1
    assert confirm_import(run(account, [dic], "dic"))["created"] == 0  # diciembre solo no basta

    juntos = confirm_import(run(account, [nov, dic], "dos"))
    assert (juntos["created"], juntos["replaced"], juntos["skipped_duplicates"]) == (2, 1, 1)
    assert not Transaction.objects.filter(origin="SNAPSHOT", status="CONFIRMED").exists()
    assert (get_position(account, aaa).quantity, get_position(account, bbb).quantity) == (5, 4)


def test_a4_mismo_dia_y_cantidad_con_distinto_precio_son_dos_operaciones():
    docs = [
        doc("a", "confirmation", [conf("BUY", "AAA", "1", "10")]),
        doc("b", "confirmation", [conf("BUY", "AAA", "1", "12", time="2:00:00 PM")]),
    ]
    assert sorted(e["price"] for e in collect_events(docs)) == ["10", "12"]


@pytest.mark.parametrize("qty", ["1", "2", "3", "4", "5", "6", "7", "8"])
def test_a5_compra_y_venta_del_mismo_dia_en_un_estado(account, qty):  # noqa: F811
    docs = [doc("s", "statement", [
        stmt("SELL", "AAA", qty, "11", str(int(qty) * 11)),
        stmt("BUY", "AAA", qty, "10", f"-{int(qty) * 10}"),
    ])]  # fmt: skip
    assert confirm_import(run(account, docs))["created"] == 2


def test_a8_una_compra_anterior_a_una_venta_queda_pendiente_sin_tumbar_el_lote(account):  # noqa: F811
    confirm_import(run(account, [doc("s", "statement", [
        stmt("BUY", "BBB", "2", "10", "-20", date="2026-11-10"),
        stmt("SELL", "BBB", "1", "10", "10", date="2026-11-20"),
    ])], name="1"))  # fmt: skip
    result = confirm_import(run(account, [doc("s0", "statement", [
        stmt("BUY", "BBB", "1", "9", "-9", date="2026-11-01"),
        stmt("BUY", "CCC", "1", "9", "-9", date="2026-11-01"),
    ])], name="2"))  # fmt: skip
    assert (result["created"], result["discrepancies"]) == (1, 1)


def test_vender_de_mas_queda_pendiente_y_lo_demas_se_anexa(account):  # noqa: F811
    docs = [doc("s", "statement", [
        cash("CDEP", "50", date="2026-11-17"),
        stmt("BUY", "AAA", "1", "10", "-10", date="2026-11-18"),
        stmt("SELL", "AAA", "5", "10", "50", date="2026-11-19"),
    ])]  # fmt: skip
    result = confirm_import(run(account, docs))
    assert (result["created"], result["cash_events"], result["discrepancies"]) == (1, 1, 1)
    assert get_position(account, Instrument.objects.get(name="AAA")).quantity == 1


def test_confirmar_no_duplica_una_referencia_registrada_despues_de_la_vista_previa(account):  # noqa: F811
    """Cubre la mutación que sobrevivía: quitar la comprobación de referencia al confirmar."""
    docs = [doc("s", "statement", [stmt("BUY", "AAA", "1", "10", "-10", date="2026-11-18")])]
    first, second = run(account, docs, name="1"), run(account, docs, name="2")
    confirm_import(first)
    with pytest.raises(ImportError_, match="cambió desde la vista previa"):
        confirm_import(second)
    confirm_import(second)
    assert Transaction.objects.count() == 1


def test_un_fallo_inesperado_al_anexar_no_deja_nada_a_medias(account, monkeypatch):  # noqa: F811
    import modules.imports.drivewealth_ledger as mod
    from modules.portfolio.models import CashEvent

    def boom(**kwargs):
        raise mod.LedgerError("fallo simulado")

    monkeypatch.setattr(mod, "record_sell", boom)
    docs = [doc("s", "statement", [
        cash("CDEP", "50", date="2026-11-17"),
        stmt("BUY", "AAA", "1", "10", "-10", date="2026-11-18"),
        stmt("SELL", "AAA", "1", "10", "10", date="2026-11-19"),
    ])]  # fmt: skip
    batch = run(account, docs)
    with pytest.raises(ImportError_, match="fallo simulado"):
        confirm_import(batch)
    assert not Transaction.objects.exists() and not CashEvent.objects.exists()
    batch.refresh_from_db()
    assert batch.status == "PREVIEW"
