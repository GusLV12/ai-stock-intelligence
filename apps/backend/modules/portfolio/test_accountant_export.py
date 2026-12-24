import io
from datetime import UTC, datetime
from decimal import Decimal as D

import openpyxl
import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from modules.accounts.models import InvestmentAccount
from modules.instruments.models import Instrument, InstrumentIdentifier
from modules.pricing.models import PriceIndex
from modules.pricing.services import record_fx

from .services import record_buy, record_cash_event, record_sell

URL = "/api/v1/tax/accountant.xlsx"


def at(year, month, day):
    return datetime(year, month, day, 17, tzinfo=UTC)


def make_user(name):
    user = get_user_model().objects.create_user(name, password="x")
    account = InvestmentAccount.objects.create(owner=user, name="Cuenta Ficticia", broker="GBM_USA")
    client = APIClient()
    client.force_authenticate(user)
    return account, client


def instrument(ticker, asset_class="STOCK"):
    item = Instrument.objects.create(name=f"Empresa {ticker}", asset_class=asset_class)
    InstrumentIdentifier.objects.create(instrument=item, kind="TICKER", value=ticker)
    return item


@pytest.fixture
def book(db):
    """Dos compras de AAA y una venta en 2025 que toma de ambas; un fondo vendido en 2026 y un dividendo."""
    account, client = make_user("demo")
    aaa, fund = instrument("AAA"), instrument("=FND", "ETF")
    record_buy(account=account, instrument=aaa, quantity=D(1), price=D(100), executed_at=at(2025, 3, 4))
    record_buy(account=account, instrument=aaa, quantity=D(2), price=D(110), executed_at=at(2025, 4, 8))
    record_sell(
        account=account, instrument=aaa, quantity=D(2), price=D(130), executed_at=at(2025, 6, 3), fees=D(1)
    )
    record_buy(account=account, instrument=fund, quantity=D(1), price=D(50), executed_at=at(2026, 3, 3))
    record_sell(account=account, instrument=fund, quantity=D(1), price=D(40), executed_at=at(2026, 6, 2))
    for kind, amount in (("DIVIDEND", D(10)), ("WITHHOLDING", D(1))):
        record_cash_event(
            account=account, kind=kind, amount=amount, instrument=aaa, occurred_at=at(2025, 6, 3)
        )
    return account, client


def save_rates():
    for day, rate in [
        (at(2025, 3, 4), 20), (at(2025, 4, 8), 21), (at(2025, 6, 3), 19), (at(2026, 3, 3), 18), (at(2026, 6, 2), 17),
        # FIX publicado en el DOF el día anterior a cada operación
        (at(2025, 2, 28), 20), (at(2025, 4, 4), 21), (at(2025, 5, 30), 19), (at(2026, 2, 27), 18), (at(2026, 5, 29), 17),
    ]:  # fmt: skip
        record_fx("USD", "MXN", D(rate), "BANXICO_FIX", day)
    for year in (2025, 2026):
        for month in range(1, 7):
            PriceIndex.objects.create(month=datetime(year, month, 1).date(), value=D(100))


def load(client):
    response = client.get(URL)
    assert response.status_code == 200
    assert response["Content-Disposition"] == 'attachment; filename="resumen-contador.xlsx"'
    return openpyxl.load_workbook(io.BytesIO(response.content))


def table(ws):
    header, *rows = ws.iter_rows(min_row=3, values_only=True)
    return [dict(zip(header, r, strict=True)) for r in rows]


def sections(ws):
    """{(sección, concepto): valores por año}"""
    out, current = {}, None
    for label, *values in ws.iter_rows(min_row=5, values_only=True):
        if label and all(v is None for v in values):
            current = label
        elif label:
            out[current, label] = values
    return out


def test_reune_los_ejercicios_con_las_cifras_de_la_pantalla(book):
    _, client = book
    save_rates()
    wb = load(client)
    assert wb.sheetnames == ["Resumen", "Ventas", "Compras de cada venta", "Dividendos"]
    first, second = table(wb["Ventas"])
    assert (first["Ejercicio"], first["Resultado"], first["Tipo"]) == (2025, 49, "Acción")  # 259 - 100 - 110
    assert first["Resultado MXN (A)"] == 259 * 19 - 100 * 20 - 110 * 21
    # Promedio en pesos de las tres acciones, por las dos vendidas; el INPC no cambia
    assert first["Resultado MXN (B)"] == pytest.approx(259 * 19 - (100 * 20 + 220 * 21) * 2 / 3, abs=0.01)
    assert second["Tipo"] == "Fondo" and second["Datos"] == "Documentados"
    lots = table(wb["Compras de cada venta"])
    assert [(x["Venta n.º"], x["Títulos"], x["Costo MXN"]) for x in lots] == [
        (1, 1, 2000),
        (1, 1, 2310),
        (2, 1, 900),
    ]
    (paid,) = table(wb["Dividendos"])
    assert (paid["Dividendo bruto"], paid["Retención"], paid["Dividendo bruto MXN"]) == (10, 1, 190)
    summary = sections(wb["Resumen"])
    for year, column in ((2025, 0), (2026, 1)):
        screen = client.get(f"/api/v1/tax/years/{year}/summary").json()
        average = client.get(f"/api/v1/tax/years/{year}/average-cost").json()["totals"]
        shown = {
            key: D(str(values[column]))
            for key, values in summary.items()
            if key[0] and "Referencia" in key[0]
        }
        assert shown["Referencia A en pesos: PEPS y FIX de cada fecha", "Resultado"] == D(
            screen["mxn"]["result"]
        )
        assert shown["Referencia B en pesos: costo promedio actualizado por INPC", "Resultado"] == D(average["result_mxn"])  # fmt: skip


def test_los_dividendos_en_pesos_se_redondean_una_sola_vez(db):
    account, client = make_user("demo")
    item = instrument("AAA")
    for day in (1, 2, 3):
        record_fx("USD", "MXN", D("18.5"), "BANXICO_FIX", at(2026, 6, day))
        record_cash_event(
            account=account, kind="DIVIDEND", amount=D("0.17"), instrument=item, occurred_at=at(2026, 6, day)
        )
    shown = sections(load(client)["Resumen"])["Dividendos en USD", "Dividendo bruto MXN"][0]
    screen = client.get("/api/v1/tax/years/2026/summary").json()["mxn"]["dividends"]
    assert (
        D(str(shown)) == D(screen) == D("9.44")
    )  # 3 x 3.145 = 9.435; redondeando cada fila daría 9.42 o 9.45


def test_sin_tipo_de_cambio_el_total_no_se_inventa(book):
    summary = sections(load(book[1])["Resumen"])
    a = "Referencia A en pesos: PEPS y FIX de cada fecha"
    assert summary[a, "Resultado"][:2] == ["No disponible"] * 2
    assert summary["Ventas en USD", "Resultado"][:2] == [49, -10]
    assert summary["Dividendos en USD", "Dividendo bruto MXN"][:2] == ["No disponible", 0]


def test_no_lleva_formulas_ni_el_nombre_de_la_cuenta(book):
    wb = load(book[1])
    cells = [c for ws in wb for row in ws.iter_rows() for c in row if c.value is not None]
    assert not [c.coordinate for c in cells if c.data_type == "f"]
    assert table(wb["Ventas"])[1]["Emisora"] == "=FND"
    assert not [c for c in cells if "Cuenta Ficticia" in str(c.value)]


def test_una_venta_estimada_se_senala(book):
    account, client = book
    item = instrument("BBB")
    record_buy(
        account=account,
        instrument=item,
        quantity=D(1),
        price=D(10),
        executed_at=at(2026, 4, 1),
        origin="SNAPSHOT",
    )
    record_sell(account=account, instrument=item, quantity=D(1), price=D(12), executed_at=at(2026, 5, 5))
    wb = load(client)
    row = next(r for r in table(wb["Ventas"]) if r["Emisora"] == "BBB")
    assert "costo estimado" in row["Datos"]
    assert any("costo estimado: 1." in str(c.value) for c in wb["Resumen"]["A"])


def test_cada_usuario_ve_solo_lo_suyo_y_sin_datos_lo_dice(book):
    _, other = make_user("otra")
    response = other.get(URL)
    assert response.status_code == 404
    assert response.json()["detail"] == "Todavía no hay ventas ni dividendos que resumir."
