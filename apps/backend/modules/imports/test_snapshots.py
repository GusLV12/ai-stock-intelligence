import io
from datetime import UTC, datetime
from decimal import Decimal as D

import openpyxl
import pytest
from django.contrib.auth import get_user_model

from modules.accounts.models import InvestmentAccount
from modules.instruments.models import Instrument, InstrumentIdentifier
from modules.portfolio.dashboard import report_dashboard
from modules.portfolio.fiscal import sales_for_year
from modules.portfolio.services import get_position, record_buy, record_sell

from .gbm_positions import as_of_from_filename, money, parse_portfolio_xlsx
from .services import ImportError_
from .snapshots import apply_opening_balances, import_snapshot, reconcile

HEADER = ["Emisora/Fondo", "Títulos", "Costo promedio", "Precio mercado", "PPP", "Valor mercado",
          "P / M", "% Var. Hist.", "% Var. Dia.", "Imp X Cto", "% Cartera"]  # fmt: skip
AS_OF = datetime(2026, 11, 13, 23, 38, tzinfo=UTC)


def make_xlsx(rows, cash="$0.010", cash_label="efectivo"):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Mercado de Capitales USA"])
    ws.append(HEADER)
    for r in rows:
        ws.append(r)
    ws.append([])
    ws.append(["Liquidez"])
    ws.append(HEADER)
    ws.append([cash_label, "-", "-", "-", "-", cash, "-", "-", "-", "-", "0.00%"])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


ROWS = [
    ["AAA", 0.74298378, "$100.00", "$110.00", "-", "$81.73", "$7.43", "10%", "-1%", "$74.30", "1%"],
    ["BBB", 5.5, "$20.50", "$19.00", "-", "$104.50", "-$8.25", "-7%", "0%", "$112.75", "2%"],
]


@pytest.fixture
def account(db):
    user = get_user_model().objects.create_user("demo", password="x")
    return InvestmentAccount.objects.create(owner=user, name="GBM", broker="GBM_USA")


def test_money_y_fecha_del_nombre():
    assert money("$1,418.18") == D("1418.18")
    assert money("-$42.53") == D("-42.53")
    assert money("-") is None and money(None) is None
    assert as_of_from_filename("App_GBM_Detalle_Portafolio_USA_1794613125783.xlsx") == datetime(
        2026, 11, 13, 23, 38, 45, tzinfo=UTC
    )


def test_parser_lee_posiciones_y_efectivo():
    parsed = parse_portfolio_xlsx(make_xlsx(ROWS))
    assert [ln["ticker"] for ln in parsed["lines"]] == ["AAA", "BBB"]
    assert parsed["lines"][0]["quantity"] == D("0.74298378")  # sin ruido de float
    assert parsed["lines"][1]["average_cost"] == D("20.50")
    assert parsed["cash"] == D("0.010")


def test_parser_ignora_tabla_adicional_y_conserva_liquidez():
    wb = openpyxl.load_workbook(io.BytesIO(make_xlsx(ROWS)))
    ws = wb.active
    ws.insert_rows(6, 3)
    ws.cell(6, 1, "Otra sección")
    for index, value in enumerate(["Emisora", "Tipo", "Fecha de operación"], start=1):
        ws.cell(7, index, value)
    buf = io.BytesIO()
    wb.save(buf)

    parsed = parse_portfolio_xlsx(buf.getvalue())
    assert [line["ticker"] for line in parsed["lines"]] == ["AAA", "BBB"]
    assert parsed["cash"] == D("0.010")

    ws.cell(8, 1, "ZZZ")
    ws.cell(8, 2, "Compra")
    buf = io.BytesIO()
    wb.save(buf)
    parsed = parse_portfolio_xlsx(buf.getvalue())
    # Lo que no es una acción se omite y se informa; las posiciones se importan igual.
    assert [line["ticker"] for line in parsed["lines"]] == ["AAA", "BBB"]
    assert parsed["omitted"] == ["ZZZ · Compra"]


def test_rechaza_reporte_distinto_con_misma_fecha(account):
    from django.db import IntegrityError, transaction

    from .models import PositionSnapshot

    import_snapshot(account, make_xlsx(ROWS), as_of=AS_OF)
    with pytest.raises(ImportError_, match="misma fecha y hora"):
        import_snapshot(account, make_xlsx(ROWS[:1]), as_of=AS_OF)
    with pytest.raises(IntegrityError), transaction.atomic():
        PositionSnapshot.objects.create(account=account, file_sha256="f" * 64, as_of=AS_OF)


def test_misma_fotografia_con_efectivo_distinto_no_se_duplica_y_oculta_total(account):
    from modules.intelligence.holdings import load_holdings
    from modules.mcp_access.services import create_credential
    from modules.mcp_access.tools import portfolio_summary
    from modules.portfolio.dashboard import report_dashboard

    from .models import PositionSnapshot, SnapshotEvidence
    from .sync import reconcile_cash

    original = import_snapshot(account, make_xlsx(ROWS, cash="$5.00"), as_of=AS_OF)
    without_cash = make_xlsx(ROWS, cash="-")
    same = import_snapshot(account, without_cash, filename="reporte.xlsx", as_of=AS_OF)
    assert same.pk == original.pk and PositionSnapshot.objects.count() == 1
    assert SnapshotEvidence.objects.count() == 1 and original.cash_amount == D(5)
    assert reconcile_cash(original)["status"] == "no_comparable"
    dashboard = report_dashboard(account.owner)
    assert dashboard["report"]["cash_conflict"] is True
    assert dashboard["totals_by_currency"]["USD"]["cash"] is None
    assert dashboard["totals_by_currency"]["USD"]["total_value"] is None
    loaded = load_holdings(account.owner, [account.id])
    assert not any(h.asset_class == "CASH" for h in loaded["holdings"])
    assert loaded["provenance"]["cash_reports"][0]["conflict"] is True
    cred, _ = create_credential(account.owner, "prueba", ["portfolio:read"], [account])
    assert portfolio_summary(cred)["totals_by_currency"]["USD"]["total_value"] is None
    with pytest.raises(ImportError_, match="ya fue cargado"):
        import_snapshot(account, without_cash, as_of=AS_OF)
    assert not account.transactions.exists()


def test_rechaza_precio_conflictivo_en_la_misma_fecha(account):
    from modules.pricing.services import record_price

    ins = Instrument.objects.create(asset_class="STOCK", name="AAA", quantity_scale=8)
    InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value="AAA")
    record_price(ins, D(999), "GBM_REPORT", AS_OF)
    with pytest.raises(ImportError_, match="precio distinto"):
        import_snapshot(account, make_xlsx(ROWS), as_of=AS_OF)


def test_formato_desconocido_se_rechaza():
    wb = openpyxl.Workbook()
    wb.active.append(["otra", "cosa"])
    buf = io.BytesIO()
    wb.save(buf)
    with pytest.raises(ImportError_, match="Formato no reconocido"):
        parse_portfolio_xlsx(buf.getvalue())
    with pytest.raises(ImportError_):
        parse_portfolio_xlsx(b"no es un xlsx")


def test_snapshot_sin_historial_da_falta_en_libro_y_no_crea_movimientos(account):
    content = make_xlsx(ROWS)  # una sola vez: openpyxl embebe la hora de creación en el archivo
    snap = import_snapshot(account, content, as_of=AS_OF)
    assert {r["status"] for r in reconcile(snap)} == {"falta_en_libro"}
    assert account.transactions.count() == 0
    with pytest.raises(ImportError_, match="ya fue cargado"):
        import_snapshot(account, content, as_of=AS_OF)


def test_saldo_de_apertura_crea_lotes_y_concilia_ok(account):
    snap = import_snapshot(account, make_xlsx(ROWS), as_of=AS_OF)
    result = apply_opening_balances(snap)
    assert sorted(result["created"]) == ["AAA", "BBB"] and result["skipped"] == []
    ins = Instrument.objects.get(name="AAA")
    assert ins.quantity_scale == 8
    pos = get_position(account, ins)
    assert (pos.quantity, pos.average_cost) == (D("0.74298378"), D(100))
    assert {r["status"] for r in reconcile(snap)} == {"ok"}
    with pytest.raises(ImportError_, match="ya fue aplicado"):
        apply_opening_balances(snap)


def test_apertura_no_suma_sobre_posicion_existente(account):
    ins = Instrument.objects.create(asset_class="STOCK", name="AAA", quantity_scale=8)
    InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value="AAA")
    record_buy(account=account, instrument=ins, quantity=D(1), price=D(90), executed_at=AS_OF)
    snap = import_snapshot(account, make_xlsx(ROWS), as_of=AS_OF)
    result = apply_opening_balances(snap)
    assert result["created"] == ["BBB"]
    assert result["skipped"][0]["ticker"] == "AAA"
    assert get_position(account, ins).quantity == D(1)  # intacta
    rec = {r["ticker"]: r for r in reconcile(snap)}
    assert rec["AAA"]["status"] == "diferencia"


def test_conciliacion_detecta_posicion_que_el_reporte_no_trae(account):
    ins = Instrument.objects.create(asset_class="STOCK", name="ZZZ", quantity_scale=8)
    InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value="ZZZ")
    record_buy(account=account, instrument=ins, quantity=D(2), price=D(10), executed_at=AS_OF)
    snap = import_snapshot(account, make_xlsx(ROWS), as_of=AS_OF)
    assert any(r["status"] == "falta_en_reporte" and r["ticker"] == "ZZZ" for r in reconcile(snap))


def test_venta_sobre_lote_de_apertura_queda_marcada_en_el_centro_fiscal(account):
    snap = import_snapshot(account, make_xlsx(ROWS), as_of=AS_OF)
    apply_opening_balances(snap)
    ins = Instrument.objects.get(name="BBB")
    record_sell(account=account, instrument=ins, quantity=D("1.5"), price=D(25),
                executed_at=datetime(2026, 12, 1, tzinfo=UTC))  # fmt: skip
    sale = sales_for_year(account.owner, 2026)[0]
    assert any("costo de apertura" in p for p in sale["pending"])
    assert sale["realized_pnl_book"] == D("1.5") * (25 - D("20.5"))


def test_solo_cuentas_gbm(db):
    user = get_user_model().objects.create_user("x", password="x")
    mp = InvestmentAccount.objects.create(owner=user, name="MP", broker="MERCADO_PAGO")
    with pytest.raises(ImportError_, match="GBM"):
        import_snapshot(mp, make_xlsx(ROWS), as_of=AS_OF)


def test_api_snapshot_conciliacion_y_apertura(account):
    from django.core.files.uploadedfile import SimpleUploadedFile
    from rest_framework.test import APIClient

    client = APIClient()
    client.force_authenticate(account.owner)
    f = SimpleUploadedFile("App_GBM_Detalle_Portafolio_USA_1794613125783.xlsx", make_xlsx(ROWS))
    r = client.post("/api/v1/imports/positions", {"account": account.id, "file": f}, format="multipart")
    assert r.status_code == 201, r.content
    data = r.json()
    assert data["as_of"].startswith("2026-11-13T23:38:45")  # tomada del nombre del archivo
    assert data["summary"] == {"falta_en_libro": 2} and data["cash"].startswith("0.01")
    sid = data["id"]

    r = client.post(f"/api/v1/snapshots/{sid}/opening-balances")
    assert r.status_code == 400
    assert not account.transactions.exists()

    otro = APIClient()
    otro.force_authenticate(get_user_model().objects.create_user("otro", password="x"))
    assert otro.get(f"/api/v1/snapshots/{sid}/reconciliation").status_code == 404
    assert otro.post(f"/api/v1/snapshots/{sid}/opening-balances").status_code == 404


@pytest.mark.parametrize("label", ["efectivo", "liquidez", "Liquidez"])
def test_el_efectivo_se_lee_con_cualquiera_de_los_dos_nombres(label):
    parsed = parse_portfolio_xlsx(make_xlsx(ROWS, cash="$5.00", cash_label=label))
    assert parsed["cash"] == D(5) and len(parsed["lines"]) == 2


def test_las_filas_que_no_son_acciones_se_guardan_y_se_avisan(account):
    wb = openpyxl.load_workbook(io.BytesIO(make_xlsx(ROWS)))
    ws = wb.active
    ws.append(["Emisora", "Tipo", "Fecha de operación"])
    ws.append(["ZZZ", "Call", "2026-12-18"])
    buf = io.BytesIO()
    wb.save(buf)

    snap = import_snapshot(account, buf.getvalue(), as_of=AS_OF)
    assert snap.lines.count() == 2
    assert snap.omitted == ["ZZZ · Call · 2026-12-18"]
    assert report_dashboard(account.owner)["report"]["omitted"] == snap.omitted
