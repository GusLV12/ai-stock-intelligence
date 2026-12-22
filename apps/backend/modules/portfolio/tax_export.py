"""Libro de Excel del ejercicio: las mismas cifras que la pantalla y el CSV, como números."""

import io
from decimal import Decimal

import openpyxl
from openpyxl.styles import Alignment, Font

from .fiscal import MX

QTY = "#,##0.########"
MONEY = "#,##0.00"
RATE = "#,##0.0000"
# (título, clave de la venta, formato de número, ancho)
COLUMNS = [
    ("Fecha México", "executed_at", "yyyy-mm-dd", 14),
    ("Cuenta", "account", None, 18),
    ("Emisora", "instrument", None, 30),
    ("Símbolo", "ticker", None, 10),
    ("Moneda", "currency", None, 9),
    ("Cantidad", "quantity", QTY, 14),
    ("Ingreso bruto", "gross_proceeds", MONEY, 15),
    ("Comisión", "fees", MONEY, 11),
    ("Costo FIFO", "cost_basis_book", MONEY, 15),
    ("Resultado contable", "realized_pnl_book", MONEY, 18),
    ("Tipo de cambio venta (FIX)", "fx_sale", RATE, 24),
    ("Ingreso neto MXN", "net_proceeds_mxn", MONEY, 17),
    ("Costo MXN", "cost_mxn", MONEY, 15),
    ("Resultado MXN (referencia)", "result_mxn", MONEY, 25),
    ("Pendientes", "pending", None, 70),
]
AVERAGE = [
    ("Fecha México", "executed_at", "yyyy-mm-dd", 14),
    ("Cuenta", "account", None, 18),
    ("Símbolo", "ticker", None, 10),
    ("Clase", "asset_class", None, 10),
    ("Cantidad", "quantity", QTY, 14),
    ("Ingreso neto MXN", "proceeds_mxn", MONEY, 17),
    ("Costo promedio MXN", "cost_mxn", MONEY, 19),
    ("Costo promedio actualizado MXN", "updated_cost_mxn", MONEY, 30),
    ("Resultado MXN (referencia)", "result_mxn", MONEY, 25),
    ("Con datos estimados", "estimated", None, 19),
    ("Falta", "reason", None, 40),
]
PESOS = [
    ("Ingreso neto de las ventas", "net_proceeds"),
    ("Costo al tipo de cambio de compra", "cost"),
    ("Resultado en pesos", "result"),
    ("· de ventas documentadas", "result_documented"),
    ("· de ventas con datos estimados", "result_estimated"),
    ("Dividendos", "dividends"),
    ("Retenciones", "withholding"),
]


def _put(ws, row, column, value, number_format=None, bold=False):
    cell = ws.cell(row, column)
    cell.value = value
    if isinstance(value, str):
        cell.data_type = "s"  # un texto que empiece con "=" nunca se guarda como fórmula
    if number_format:
        cell.number_format = number_format
    if bold:
        cell.font = Font(bold=True)
    return cell


def _average_sheet(wb, average: dict):
    ws = wb.create_sheet("Costo promedio")
    _put(ws, 1, 1, average["note"]).alignment = Alignment(wrap_text=True, vertical="top")
    ws.merge_cells("A1:K1")
    ws.row_dimensions[1].height = 34
    for i, (title, _, _, width) in enumerate(AVERAGE, 1):
        _put(ws, 3, i, title, bold=True)
        ws.column_dimensions[openpyxl.utils.get_column_letter(i)].width = width
    for r, sale in enumerate(average["rows"], 4):
        for i, (_, key, number_format, _) in enumerate(AVERAGE, 1):
            value = sale[key]
            if key == "executed_at":
                value = value.astimezone(MX).date()
            elif key == "estimated":
                value = "Sí" if value else "No"
            _put(ws, r, i, value, number_format)
    ws.freeze_panes = "A4"


def build_xlsx(year: int, summary: dict, sales: list, average: dict) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Resumen"
    ws.column_dimensions["A"].width = 36
    for letter in "BCDE":
        ws.column_dimensions[letter].width = 20
    _put(ws, 1, 1, f"Ventas del ejercicio {year}", bold=True)
    _put(ws, 2, 1, summary["warning"]).alignment = Alignment(wrap_text=True, vertical="top")
    ws.merge_cells("A2:E2")
    ws.row_dimensions[2].height = 62

    for i, title in enumerate(
        ["Moneda", "Ingreso bruto", "Comisión", "Costo contable", "Resultado contable"], 1
    ):
        _put(ws, 4, i, title, bold=True)
    row = 5
    for currency, t in summary["by_currency"].items():
        _put(ws, row, 1, currency)
        for i, key in enumerate(["gross_proceeds", "fees", "cost_basis_book", "realized_pnl_book"], 2):
            _put(ws, row, i, Decimal(t[key]), MONEY)
        row += 1

    mxn = summary["mxn"]
    _put(ws, row + 1, 1, "En pesos, de referencia", bold=True)
    _put(ws, row + 2, 1, mxn["source"])
    row += 3
    for label, key in PESOS:
        _put(ws, row, 1, label)
        value = mxn[key]
        _put(ws, row, 2, "No disponible" if value is None else Decimal(value), MONEY)
        row += 1
    _put(ws, row, 1, "Operaciones sin tipo de cambio")
    _put(ws, row, 2, mxn["missing_rates"])

    detail = wb.create_sheet("Ventas")
    for i, (title, _, _, width) in enumerate(COLUMNS, 1):
        _put(detail, 1, i, title, bold=True)
        detail.column_dimensions[openpyxl.utils.get_column_letter(i)].width = width
    for r, sale in enumerate(sales, 2):
        for i, (_, key, number_format, _) in enumerate(COLUMNS, 1):
            value = sale[key]
            if key == "executed_at":
                value = value.astimezone(MX).date()
            elif key == "pending":
                value = "; ".join(value)
            _put(detail, r, i, value, number_format)
    detail.freeze_panes = "A2"
    detail.auto_filter.ref = detail.dimensions

    _average_sheet(wb, average)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
