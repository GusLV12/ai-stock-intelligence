"""Regresiones de la sincronización halladas en la auditoría (datos ficticios)."""

from datetime import timedelta
from decimal import Decimal as D

import pytest

from modules.portfolio.models import Transaction
from modules.portfolio.services import get_position, record_buy

from .services import ImportError_
from .sync import apply_snapshot_sync, plan_snapshot_sync
from .test_sync import D1, D2, account, instrument, row, snap  # noqa: F401 - fixture


def hold(owner, ticker, qty, cost):
    ins = instrument(ticker)
    record_buy(
        account=owner, instrument=ins, quantity=D(qty), price=D(cost), executed_at=D1 - timedelta(days=5)
    )
    return ins


def test_a3_no_se_aplica_un_reporte_anterior_a_otro_ya_aplicado(account):  # noqa: F811
    hold(account, "AAA", "5", "10")
    apply_snapshot_sync(snap(account, [row("AAA", 5, "$10.00")], D2))  # sin cambios: no crea movimientos
    older = snap(account, [row("AAA", 9, "$10.00")], D1)
    with pytest.raises(ImportError_, match="posteriores"):
        plan_snapshot_sync(older)


@pytest.mark.parametrize(("qty", "avg"), [(20, "$50.00"), (11, "$50.00")])
def test_a6_a7_split_o_costo_imposible_no_se_aplican(account, qty, avg):  # noqa: F811
    ins = hold(account, "AAA", "10", "100")
    report = snap(account, [row("AAA", qty, avg), row("BBB", 1, "$5.00")], D2)
    plan = plan_snapshot_sync(report)
    blocked = next(m for m in plan["moves"] if m["ticker"] == "AAA")
    assert blocked["blocked"] and blocked["price"] is None
    assert (plan["summary"]["blocked"], plan["summary"]["buys"]) == (1, 1)
    result = apply_snapshot_sync(report)
    assert [c["ticker"] for c in result["created"]] == ["BBB"]
    assert get_position(account, ins).quantity == 10
    report.refresh_from_db()
    assert report.synced_at is None


def test_si_el_libro_no_queda_igual_al_reporte_no_se_guarda_nada(account, monkeypatch):  # noqa: F811
    """Cubre la mutación que sobrevivía: quitar la verificación final."""
    import modules.imports.sync as mod

    real = mod.record_buy
    monkeypatch.setattr(mod, "record_buy", lambda **kw: real(**{**kw, "quantity": kw["quantity"] / 2}))
    report = snap(account, [row("AAA", 2, "$10.00")], D1)
    with pytest.raises(ImportError_, match="no cuadra"):
        apply_snapshot_sync(report)
    assert not Transaction.objects.exists()
