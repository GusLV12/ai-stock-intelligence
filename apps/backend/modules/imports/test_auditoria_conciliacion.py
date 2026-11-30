"""Auditoría de la conciliación y de los lectores: casos límite con datos ficticios.

Cubre tolerancias exactas, posiciones fantasma, el XLSX de GBM con formatos raros y las convenciones de
signo de los PDF de DriveWealth (ventas con cantidad negativa, importes entre paréntesis)."""

from datetime import UTC, datetime
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model

from modules.accounts.models import InvestmentAccount
from modules.instruments.models import Instrument, InstrumentIdentifier
from modules.portfolio.services import record_buy, record_sell

from .drivewealth import parse_activity_text, parse_confirmation_text
from .gbm_positions import money, parse_portfolio_xlsx, quantity
from .models import PositionSnapshot, SnapshotLine
from .pending import pending_sales
from .services import ImportError_
from .snapshots import import_snapshot, reconcile
from .test_snapshots import AS_OF, make_xlsx


@pytest.fixture
def account(db):
    user = get_user_model().objects.create_user("auditor", password="x")
    return InvestmentAccount.objects.create(owner=user, name="GBM", broker="GBM_USA")


def _instrument(ticker, scale=8):
    ins = Instrument.objects.create(asset_class="STOCK", name=ticker, quantity_scale=scale)
    InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value=ticker)
    return ins


def _row(ticker, qty, cost="$100.00"):
    return [ticker, qty, cost, "$100.00", "-", "$1.00", "$0.00", "0%", "0%", "$1.00", "1%"]


def _status(account, qty_report, cost_report="$100.00", qty_ledger="1", cost_ledger="100"):
    ins = _instrument("AAA")
    record_buy(
        account=account, instrument=ins, quantity=D(qty_ledger), price=D(cost_ledger), executed_at=AS_OF
    )
    snap = import_snapshot(account, make_xlsx([_row("AAA", qty_report, cost_report)]), as_of=AS_OF)
    return {r["ticker"]: r for r in reconcile(snap)}["AAA"]


# --- tolerancias de la conciliación -----------------------------------------------------------


def test_cantidad_en_el_limite_de_tolerancia_es_ok_y_un_poco_mas_es_diferencia(account):
    assert _status(account, 1.00000001)["status"] == "ok"  # 1e-8: el límite exacto de 8 decimales


def test_cantidad_por_encima_de_tolerancia_es_diferencia(account):
    assert _status(account, 1.00000002)["status"] == "diferencia"


def test_costo_en_el_limite_de_tolerancia_es_ok(account):
    assert _status(account, 1, cost_report="$100.00", cost_ledger="100.005")["status"] == "ok"


def test_costo_por_encima_de_tolerancia_es_diferencia(account):
    assert _status(account, 1, cost_report="$100.00", cost_ledger="100.006")["status"] == "diferencia"


def test_reporte_sin_costo_no_genera_diferencia_si_la_cantidad_coincide(account):
    assert _status(account, 1, cost_report="-")["status"] == "ok"


def test_diferencia_conserva_el_signo_de_la_cantidad(account):
    mas = _status(account, 3, qty_ledger="1")
    assert mas["status"] == "diferencia" and mas["quantity_diff"] == D(2)


def test_el_ticker_del_reporte_no_distingue_mayusculas(account):
    ins = _instrument("AAA")
    record_buy(account=account, instrument=ins, quantity=D(1), price=D(100), executed_at=AS_OF)
    snap = import_snapshot(account, make_xlsx([_row("aaa", 1)]), as_of=AS_OF)
    assert reconcile(snap)[0]["status"] == "ok"


# --- posiciones fantasma ----------------------------------------------------------------------


def test_posicion_vendida_por_completo_en_libro_aparece_como_falta_en_libro_si_el_reporte_la_trae(account):
    ins = _instrument("AAA")
    record_buy(account=account, instrument=ins, quantity=D(2), price=D(10), executed_at=AS_OF)
    record_sell(
        account=account, instrument=ins, quantity=D(2), price=D(12), executed_at=AS_OF.replace(day=14)
    )
    snap = import_snapshot(account, make_xlsx([_row("AAA", 2)]), as_of=AS_OF.replace(day=15))
    row = reconcile(snap)[0]
    assert row["status"] == "falta_en_libro" and row["ledger_quantity"] == 0


def test_posicion_vendida_por_completo_no_se_reporta_como_falta_en_reporte(account):
    ins = _instrument("AAA")
    record_buy(account=account, instrument=ins, quantity=D(2), price=D(10), executed_at=AS_OF)
    record_sell(
        account=account, instrument=ins, quantity=D(2), price=D(12), executed_at=AS_OF.replace(day=14)
    )
    snap = import_snapshot(account, make_xlsx([_row("BBB", 1)]), as_of=AS_OF.replace(day=15))
    assert [r["ticker"] for r in reconcile(snap)] == ["BBB"]


def test_falta_en_reporte_trae_cantidad_negativa_y_sin_costo_reportado(account):
    ins = _instrument("ZZZ")
    record_buy(account=account, instrument=ins, quantity=D("8.5"), price=D(20), executed_at=AS_OF)
    snap = import_snapshot(account, make_xlsx([_row("AAA", 1)]), as_of=AS_OF)
    row = {r["ticker"]: r for r in reconcile(snap)}["ZZZ"]
    assert row["status"] == "falta_en_reporte" and row["quantity_diff"] == D("-8.5")
    assert row["reported_average_cost"] is None


# --- compras y ventas entre reportes ----------------------------------------------------------


def _snapshot(account, day, items):
    snap = PositionSnapshot.objects.create(
        account=account, file_sha256=str(day).zfill(2) * 32, as_of=datetime(2026, 1, day, tzinfo=UTC)
    )
    for ticker, qty in items.items():
        SnapshotLine.objects.create(snapshot=snap, ticker=ticker, quantity=D(qty), raw=[])
    return snap


def test_reduccion_dentro_de_la_tolerancia_no_es_venta_pendiente(account):
    _snapshot(account, 1, {"AAA": "5.00000001"})
    _snapshot(account, 2, {"AAA": "5"})
    assert pending_sales(account) == []


def test_reduccion_justo_sobre_la_tolerancia_si_es_venta_pendiente(account):
    _snapshot(account, 1, {"AAA": "5.00000002"})
    _snapshot(account, 2, {"AAA": "5"})
    assert [p["kind"] for p in pending_sales(account)] == ["parcial"]


def test_compras_entre_reportes_no_se_confunden_con_ventas(account):
    _snapshot(account, 1, {"AAA": "1"})
    _snapshot(account, 2, {"AAA": "3", "BBB": "2"})
    assert pending_sales(account) == []


def test_tres_reportes_comparan_pares_consecutivos_sin_saltarse_ninguno(account):
    _snapshot(account, 1, {"AAA": "10", "BBB": "5"})
    _snapshot(account, 2, {"AAA": "10", "BBB": "5"})
    _snapshot(account, 3, {"AAA": "4"})
    pending = pending_sales(account)
    assert [(p["ticker"], p["kind"], p["id"]) for p in pending] == [
        ("AAA", "parcial", pending[0]["id"]),
        ("BBB", "total", pending[1]["id"]),
    ]
    assert {p["previous_snapshot"] for p in pending} == {pending[0]["previous_snapshot"]}


# --- XLSX de GBM con formatos raros -----------------------------------------------------------


def test_xlsx_con_emisoras_repetidas_se_rechaza():
    with pytest.raises(ImportError_, match="repite emisoras"):
        parse_portfolio_xlsx(make_xlsx([_row("AAA", 1), _row("AAA", 2)]))


def test_xlsx_ignora_filas_sin_titulos_pero_conserva_las_demas():
    parsed = parse_portfolio_xlsx(make_xlsx([_row("AAA", 1), _row("BBB", "-")]))
    assert [ln["ticker"] for ln in parsed["lines"]] == ["AAA"]


def test_xlsx_sin_posiciones_se_rechaza():
    with pytest.raises(ImportError_, match="no contiene posiciones"):
        parse_portfolio_xlsx(make_xlsx([]))


def test_cantidades_con_miles_y_negativas():
    assert quantity("1,234.56789012") == D("1234.56789012")
    with pytest.raises(ImportError_):
        quantity("-1")
    with pytest.raises(ImportError_):
        quantity("abc")
    with pytest.raises(ImportError_):
        quantity("NaN")


def test_importes_negativos_en_ambos_formatos():
    assert money("-$124.92") == D("-124.92")
    assert money("($124.92)") == D("-124.92")
    assert money("$0.010") == D("0.010")
    assert money("abc") is None


# --- convenciones de signo de los PDF de DriveWealth ------------------------------------------


def test_estado_compra_con_importe_entre_parentesis_y_venta_positiva():
    page = """ACTIVITY
01/15/2026 01/16/2026 USD BUY BBB - EMPRESA FICTICIA B - TRD BBB B 0.25000000 at 100.500 Principal. 0.25000000 100.500 (25.19)
01/20/2026 01/21/2026 USD SELL CCC - EMPRESA FICTICIA C - TRD CCC S 3 at 50.125 Agency. -3 50.125 150.00
"""
    compra, venta = parse_activity_text([page])["rows"]
    assert compra["operation"] == "BUY" and D(compra["amount"]) == D("-25.19")
    assert venta["operation"] == "SELL" and D(venta["quantity"]) == D(3) and D(venta["amount"]) == D("150.00")


def test_confirmacion_con_ejecuciones_identicas_no_las_funde():
    linea = "IDN  EMPRESA IDN COM  M  Sell  10:00:00 AM  -1  20.0000  1/15/2026  1/16/2026  Agency"
    page = f"""Symbol  Security  A/CType  Action  Execution Time  Quantity  Price  Trade Date  Settle Date  Capacity
{linea}
Principal Amount  ($20.00)
Net Amount  ($20.00)
{linea}
Principal Amount  ($20.00)
Net Amount  ($20.00)
"""
    rows = parse_confirmation_text([page])["rows"]
    assert len(rows) == 2 and all(r["net_amount"] == "20.00" for r in rows)


def test_confirmacion_asigna_cada_costo_a_su_propia_operacion():
    page = """Symbol  Security  A/CType  Action  Execution Time  Quantity  Price  Trade Date  Settle Date  Capacity
AAA  EMPRESA INC  M  Buy  9:30:02 AM  1  10.0000  4/22/2026  4/23/2026  Agency
Principal Amount  $10.00
Commission  $0.00
Net Amount  $10.00
BBB  OTRA INC  M  Buy  9:30:16 AM  0.5  20.0000  4/22/2026  4/23/2026  Principal
Principal Amount  $10.00
Commission  $0.50
Net Amount  $10.50
"""
    a, b = parse_confirmation_text([page])["rows"]
    assert (a["ticker"], a["commission"], a["net_amount"]) == ("AAA", "0.00", "10.00")
    assert (b["ticker"], b["commission"], b["net_amount"]) == ("BBB", "0.50", "10.50")


def test_confirmacion_rechaza_precio_negativo_y_fecha_invalida():
    page = """Symbol  Security  A/CType  Action  Execution Time  Quantity  Price  Trade Date  Settle Date  Capacity
AAA  EMPRESA INC  M  Buy  9:30:02 AM  1  -10.0  4/22/2026  4/23/2026  Agency
BBB  EMPRESA INC  M  Buy  9:30:02 AM  1  10.0  13/45/2026  4/23/2026  Agency
"""
    data = parse_confirmation_text([page])
    assert data["rows"] == [] and len(data["warnings"]) == 2
