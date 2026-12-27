"""Libro de Excel para el contador: ventas, compras de cada venta y dividendos de todos los ejercicios.

Reúne lo que ya calculan `fiscal.py`, `average_cost.py` y `dividend_tax.py`; aquí no hay otro cálculo fiscal. Las cifras van como números,
no como fórmulas, para que se vean también en el celular o en la vista previa de un correo. Un total al que le falta un
dato dice «No disponible». No lleva nombres de cuentas ni datos personales."""

import io

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from .average_cost import average_cost_year
from .dividend_tax import dividend_tax
from .fiscal import CENT, MX, ZERO, FixRates, _dividends, active_years, sales_for_year
from .models import CashEvent, LotDisposal, Transaction
from .tax_class import OTHER, SHARES

FONT = "Arial"
HEAD = PatternFill("solid", fgColor="1F3864")
SECTION = PatternFill("solid", fgColor="E8ECF4")
LINE = Border(bottom=Side(style="thin", color="D0D5E0"))
MONEY, QTY, RATE, DAY, INT = "#,##0.00;[Red]-#,##0.00;0.00", "#,##0.00######", "0.0000", "dd/mm/yyyy", "0"
MISSING = "No disponible"
BY_HAND = "Capturada a mano, sin conciliar"
KINDS = {"ETF": "Fondo", "ADR": "ADR", "CRYPTO": "Cripto"}
RULES = {SHARES: "Como acción", OTHER: "Aparte"}

# (título, clave, formato, ancho)
SALES = [
    ("Ejercicio", "year", INT, 10),
    ("Venta n.º", "number", INT, 9),
    ("Fecha de venta", "day", DAY, 12),
    ("Emisora", "ticker", None, 12),
    ("Tipo", "kind", None, 10),
    ("Regla (art. 129)", "rule", None, 24),
    ("Moneda", "currency", None, 9),
    ("Títulos", "quantity", QTY, 15),
    ("Importe", "gross", MONEY, 13),
    ("Comisión", "fees", MONEY, 11),
    ("Ingreso neto", "net", MONEY, 13),
    ("Costo PEPS", "cost", MONEY, 13),
    ("Resultado", "result", MONEY, 12),
    ("FIX de la venta", "fx", RATE, 10),
    ("Ingreso neto MXN (A)", "net_a", MONEY, 14),
    ("Costo PEPS MXN (A)", "cost_a", MONEY, 14),
    ("Resultado MXN (A)", "result_a", MONEY, 13),
    ("Ingreso neto MXN (B)", "net_b", MONEY, 14),
    ("Costo promedio MXN (B)", "average_b", MONEY, 14),
    ("Costo promedio actualizado MXN (B)", "cost_b", MONEY, 16),
    ("Resultado MXN (B)", "result_b", MONEY, 13),
    ("Datos", "data", None, 44),
]
LOTS = [
    ("Ejercicio", "year", INT, 10),
    ("Venta n.º", "number", INT, 9),
    ("Fecha de venta", "day", DAY, 12),
    ("Emisora", "ticker", None, 12),
    ("Fecha de compra", "bought", DAY, 12),
    ("Moneda", "currency", None, 9),
    ("Títulos", "quantity", QTY, 15),
    ("Costo con comisión", "cost", MONEY, 15),
    ("FIX de la compra", "fx", RATE, 11),
    ("Costo MXN", "cost_mxn", MONEY, 14),
    ("Datos", "data", None, 48),
]
DIVIDENDS = [
    ("Ejercicio", "year", INT, 10),
    ("Fecha", "day", DAY, 12),
    ("Emisora", "ticker", None, 12),
    ("Moneda", "currency", None, 9),
    ("Dividendo bruto", "gross", MONEY, 14),
    ("Retención", "withheld", MONEY, 14),
    ("FIX de la fecha", "fx", RATE, 11),
    ("Dividendo bruto MXN", "gross_mxn", MONEY, 14),
    ("Retención MXN", "withheld_mxn", MONEY, 14),
]
MONTHS = [
    ("Ejercicio", "year", INT, 10),
    ("Mes de cobro", "month", "mm/yyyy", 12),
    ("Emisoras", "names", None, 34),
    ("Menos retención MXN", "net_mxn", MONEY, 16),
    ("10 % adicional MXN", "tax_mxn", MONEY, 16),
    ("Fecha límite", "due", DAY, 12),
]
SALES_NOTE = (
    "(A) Primeras entradas, primeras salidas (PEPS), con el FIX de la fecha de cada operación. (B) Costo promedio "
    "actualizado por INPC, con el tipo de cambio publicado en el DOF el día anterior."
)
LOTS_NOTE = "Qué compras se asignaron a cada venta con primeras entradas, primeras salidas (A)."
DIVIDENDS_NOTE = "Dividendos y retenciones registrados en el libro, sumados por día y emisora."
MONTHS_NOTE = (
    "Dividendos extranjeros por mes de cobro, menos la retención del otro país, con el tipo de cambio publicado en el DOF "
    "el día anterior. No dice si ya se pagó ni incluye recargos."
)


def _purchase_data(purchase) -> str:
    """De dónde sale la compra: una fecha o un costo aproximados no deben pasar por documentados."""
    if purchase.origin == Transaction.Origin.OPENING:
        return "Saldo de apertura: fecha y costo aproximados"
    if purchase.origin == Transaction.Origin.SNAPSHOT:
        return "Estimada a partir de un reporte"
    if purchase.origin == Transaction.Origin.MANUAL and not hasattr(purchase, "import_match"):
        return BY_HAND
    return "Importada"


def _ticker(instrument) -> str:
    if instrument is None:
        return ""
    return next((i.value for i in instrument.identifiers.all() if i.kind == "TICKER"), instrument.name)


def _mxn(amount, rate):
    """Sin redondear: el total se redondea una sola vez, como en la pantalla."""
    return None if rate is None else amount * rate


def collect(user) -> dict:
    """Filas de las tres hojas. Las cifras son las mismas que muestra «Ventas por ejercicio»."""
    rates, years = FixRates(), active_years(user)
    sales, lots, dividends = [], [], {}
    for year in years:
        average = {r["id"]: r for r in average_cost_year(user, year)["rows"]}
        for s in sales_for_year(user, year):
            b, number = average[s["id"]], len(sales) + 1
            day, ticker = s["executed_at"].astimezone(MX).date(), s["ticker"] or s["instrument"]
            disposals = LotDisposal.objects.filter(sale_id=s["id"]).select_related(
                "lot__transaction__import_match"
            )
            disposals = list(disposals.order_by("lot__transaction__executed_at", "id"))
            sources = [_purchase_data(x.lot.transaction) for x in disposals]
            doubts = [p for p in s["pending"] if "estimad" in p or "apertura" in p]
            if b["estimated"] and not doubts:
                doubts.append("el costo promedio incluye compras estimadas")
            by_hand = "conciliación con estado de cuenta" in s["pending"]
            if by_hand:
                doubts.append("venta capturada a mano, sin conciliar")
            if BY_HAND in sources:
                doubts.append("alguna compra capturada a mano, sin conciliar")
            if b["reason"]:
                doubts.append(b["reason"])
            sales.append(
                {
                    "year": year, "number": number, "day": day, "ticker": ticker, "kind": KINDS.get(b["asset_class"], "Acción"),
                    "apart": b["rule"] == OTHER, "marked": b["rule_confirmed"], "rule": f"{RULES[b['rule']]}, {'marcada por el usuario' if b['rule_confirmed'] else 'por confirmar'}",
                    "currency": s["currency"], "quantity": s["quantity"], "gross": s["gross_proceeds"], "fees": s["fees"],
                    "net": s["realized_pnl_book"] + s["cost_basis_book"], "cost": s["cost_basis_book"], "result": s["realized_pnl_book"],
                    "fx": s["fx_sale"], "net_a": s["net_proceeds_mxn"], "cost_a": s["cost_mxn"], "result_a": s["result_mxn"],
                    "net_b": b["proceeds_mxn"], "average_b": b["cost_mxn"], "cost_b": b["updated_cost_mxn"], "result_b": b["result_mxn"],
                    "estimated": b["estimated"], "by_hand": by_hand or BY_HAND in sources, "data": "; ".join(doubts) or "Sin observaciones",
                }
            )  # fmt: skip
            for x, source in zip(disposals, sources, strict=True):
                bought = x.lot.transaction.executed_at
                rate = rates.get(s["currency"], bought)
                lots.append(
                    {
                        "year": year, "number": number, "day": day, "ticker": ticker, "bought": bought.astimezone(MX).date(),
                        "currency": s["currency"], "quantity": x.quantity, "cost": x.cost_basis, "fx": rate, "cost_mxn": _mxn(x.cost_basis, rate), "data": source,
                    }
                )  # fmt: skip
        for e in _dividends(user, year):
            day, ticker = e.occurred_at.astimezone(MX).date(), _ticker(e.instrument)
            row = dividends.setdefault(
                (day, ticker, e.currency),
                {"year": year, "day": day, "ticker": ticker, "currency": e.currency, "gross": ZERO, "withheld": ZERO,
                 "fx": rates.get(e.currency, e.occurred_at)},
            )  # fmt: skip
            row["gross" if e.kind == CashEvent.Kind.DIVIDEND else "withheld"] += e.amount
    paid = [dividends[key] for key in sorted(dividends)]
    for row in paid:
        row["gross_mxn"], row["withheld_mxn"] = (
            _mxn(row["gross"], row["fx"]),
            _mxn(row["withheld"], row["fx"]),
        )
    months = [r | {"names": ", ".join(r["tickers"])} for r in dividend_tax(user)["rows"]]
    return {"years": years, "sales": sales, "lots": lots, "dividends": paid, "months": months}


def _put(ws, row, column, value, number_format=None, **font):
    cell = ws.cell(row, column)
    cell.value = value
    if isinstance(value, str):
        cell.data_type = "s"  # un texto que empiece con "=" nunca se guarda como fórmula
    if number_format:
        cell.number_format = number_format
    cell.font = Font(name=FONT, **{"size": 10, **font})
    return cell


def _fit(ws, height):
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, height
    ws.sheet_properties.pageSetUpPr.fitToPage = True


def _table(wb, title, columns, rows, note):
    ws = wb.create_sheet(title)
    _put(ws, 1, 1, note, size=9, italic=True, color="555555")
    for i, (name, _, _, width) in enumerate(columns, 1):
        cell = _put(ws, 3, i, name, bold=True, color="FFFFFF")
        cell.fill = HEAD
        cell.alignment = Alignment(wrap_text=True, vertical="center", horizontal="center")
        ws.column_dimensions[get_column_letter(i)].width = width
    ws.row_dimensions[3].height = 44
    for r, row in enumerate(rows, 4):
        for i, (_, key, number_format, _) in enumerate(columns, 1):
            value = MISSING if row[key] is None else row[key]
            cell = _put(ws, r, i, value, number_format)
            cell.border = LINE
            if value == MISSING:
                cell.alignment = Alignment(horizontal="right")
            elif number_format in (None, DAY, INT) and key != "data":
                cell.alignment = Alignment(horizontal="center")
    ws.freeze_panes = "E4"
    ws.auto_filter.ref = f"A3:{get_column_letter(len(columns))}{3 + len(rows)}"
    ws.print_title_rows = "3:3"
    _fit(ws, 0)


def _total(rows, key):
    values = [r[key] for r in rows]
    return None if None in values else sum(values, ZERO).quantize(CENT)


def _questions(data, today) -> list[str]:
    first = (
        "¿Cuál de las dos referencias corresponde usar, A o B? En B, ¿el costo de cada compra se convierte con el tipo de "
        "cambio publicado en el DOF el día anterior, o ese criterio aplica solo al ingreso de la venta?"
    )
    out = [first]
    doubtful = sorted({s["ticker"] for s in data["sales"] if s["kind"] != "Acción" and not s["marked"]})
    if doubtful:
        out.append(
            f"¿Las ventas de fondos y ADR ({', '.join(doubtful)}) entran en el art. 129 de la LISR o se acumulan de otra forma?"
        )
    out.append("¿Las acciones extranjeras de estas cuentas cumplen los requisitos del art. 129?")
    if data["dividends"]:
        out.append(
            "¿Cómo se declaran los dividendos extranjeros y cómo se acredita la retención del otro país?"
        )
    if data["months"]:
        out.append(
            "¿Corresponde pagar el 10 % adicional del art. 142, fracción V, por cada mes de la hoja «10 % de dividendos»? "
            "¿También por lo que repartieron los fondos?"
        )
    if data["years"][0] < today.year:
        out.append("¿Hace falta presentar o corregir algo de ejercicios anteriores?")
    return out


def _notes(data, today) -> list[str]:
    out = []
    if today.year in data["years"]:
        out.append(
            f"{today.year} es provisional: cambia con cada operación o estado de cuenta que se cargue."
        )
    estimated = sum(1 for s in data["sales"] if s["estimated"])
    if estimated:
        out.append(
            f"Ventas con precio, fecha o costo estimado: {estimated}. La columna «Datos» de la hoja Ventas dice cuáles y por qué."
        )
    by_hand = sum(1 for s in data["sales"] if s["by_hand"])
    if by_hand:
        out.append(f"Ventas con datos capturados a mano y sin conciliar con un estado de cuenta: {by_hand}.")
    if any(s["result_a"] is None or s["result_b"] is None for s in data["sales"]) or any(
        d["fx"] is None for d in data["dividends"]
    ):
        out.append(
            "Faltan tipos de cambio o INPC: esos totales dicen «No disponible». Se traen desde «Ventas por ejercicio»."
        )
    out.append("Los tipos de cambio (FIX) y el INPC son de Banxico.")
    return out


def _summary(ws, data, today):
    years = data["years"]
    last = len(years) + 1
    ws.column_dimensions["A"].width = 58
    for i in range(2, max(last, 4) + 1):
        ws.column_dimensions[get_column_letter(i)].width = 21
    span = f"{years[0]} a {years[-1]}" if len(years) > 1 else str(years[0])
    _put(ws, 1, 1, f"Ventas y dividendos, {span}", size=14, bold=True)
    row = 2

    def paragraph(text, **font):
        nonlocal row
        width = max(last, 4)
        ws.merge_cells(start_row=row, end_row=row, start_column=1, end_column=width)
        _put(ws, row, 1, text, **font).alignment = Alignment(wrap_text=True, vertical="top")
        ws.row_dimensions[row].height = 14 * (1 + len(text) // (58 + 20 * (width - 1)))
        row += 1

    def section(title):
        nonlocal row
        for i in range(1, max(last, 4) + 1):
            ws.cell(row, i).fill = SECTION
        _put(ws, row, 1, title, bold=True)
        row += 1

    def line(label, values, number_format=MONEY, **font):
        nonlocal row
        _put(ws, row, 1, label, **font)
        for i, value in enumerate(values, 2):
            cell = _put(ws, row, i, MISSING if value is None else value, number_format, **font)
            cell.alignment = Alignment(horizontal="right")
        row += 1

    def by_year(rows):
        return [[r for r in rows if r["year"] == y] for y in years]

    def totals(label, rows, key, **font):
        line(label, [_total(group, key) for group in by_year(rows)], **font)

    paragraph(
        f"Preparado el {today:%d/%m/%Y} con las operaciones registradas en AI Stock Intelligence, de todas las cuentas. Es "
        "información contable de referencia: no determina la ganancia fiscal ni el impuesto.",
        color="555555",
    )
    row += 1
    for i, title in enumerate(
        ["Concepto", *(f"{y} (provisional)" if y == today.year else y for y in years)], 1
    ):
        cell = _put(ws, row, i, title, INT if i > 1 else None, bold=True, color="FFFFFF")
        cell.fill = HEAD
        cell.alignment = Alignment(horizontal="left" if i == 1 else "right")
    row += 1
    ws.freeze_panes = ws.cell(row, 1)

    sales, dividends = data["sales"], data["dividends"]
    for currency in sorted({s["currency"] for s in sales}):
        group = [s for s in sales if s["currency"] == currency]
        section(f"Ventas en {currency}")
        line("Número de ventas", [len(g) for g in by_year(group)], INT)
        totals("Ingreso neto de comisiones", group, "net")
        totals("Costo de compra (primeras entradas, primeras salidas)", group, "cost")
        totals("Resultado", group, "result", bold=True)
    if sales:
        section("Referencia A en pesos: PEPS y FIX de cada fecha")
        totals("Ingreso neto", sales, "net_a")
        totals("Costo", sales, "cost_a")
        totals("Resultado", sales, "result_a", bold=True)
        section("Referencia B en pesos: costo promedio actualizado por INPC")
        totals("Ingreso neto", sales, "net_b")
        totals("Costo promedio actualizado", sales, "cost_b")
        totals("Resultado", sales, "result_b", bold=True)
        apart = sorted({s["ticker"] for s in sales if s["apart"]})
        if apart:
            totals(f"   De eso, por ventas que van aparte ({', '.join(apart)})", [s for s in sales if s["apart"]], "result_b")  # fmt: skip
    carried = data["carried"]
    if any(r["shares_mxn"] is not None and r["shares_mxn"] < 0 for r in carried):
        section(
            "Pérdidas de acciones de años anteriores (referencia B, sin lo que va aparte ni actualización)"
        )
        line("Resultado de acciones", [r["shares_mxn"] for r in carried])
        line("Pérdidas anteriores que se restarían", [r["used_mxn"] for r in carried])
        line("Resultado después de restarlas", [r["after_mxn"] for r in carried], bold=True)
        line(
            "Pérdidas que quedarían por restar",
            [None if r["left"] is None else sum((x["mxn"] for x in r["left"]), ZERO) for r in carried],
        )
    for currency in sorted({d["currency"] for d in dividends}):
        group = [d for d in dividends if d["currency"] == currency]
        section(f"Dividendos en {currency}")
        totals("Dividendo bruto", group, "gross")
        totals("Retención", group, "withheld")
        totals("Dividendo bruto MXN", group, "gross_mxn")
        totals("Retención MXN", group, "withheld_mxn")
    if data["months"]:
        section("Dividendos extranjeros: 10 % adicional (art. 142, fracción V)")
        totals("Menos retención MXN, tipo de cambio del día anterior", data["months"], "net_mxn")
        totals("10 % adicional", data["months"], "tax_mxn", bold=True)
    row += 1
    section("Preguntas para el contador")
    for i, text in enumerate(_questions(data, today), 1):
        paragraph(f"{i}. {text}")
    row += 1
    section("Qué conviene saber")
    for text in _notes(data, today):
        paragraph(text)
    ws.sheet_view.showGridLines = False
    _fit(ws, 1)


def build_accountant_xlsx(user, today) -> bytes | None:
    """El libro completo, o None si todavía no hay ventas ni dividendos."""
    data = collect(user)
    if not data["years"]:
        return None
    from .tax_years import tax_years  # aquí y no arriba: ese módulo usa `api.py`, que importa este

    # Solo los años de este libro: uno marcado como declarado y ya sin movimientos no tiene columna.
    data["carried"] = [r for r in tax_years(user, today)["rows"] if r["year"] in data["years"]]
    wb = Workbook()
    wb.active.title = "Resumen"
    _summary(wb.active, data, today)
    _table(wb, "Ventas", SALES, data["sales"], SALES_NOTE)
    _table(wb, "Compras de cada venta", LOTS, data["lots"], LOTS_NOTE)
    _table(wb, "Dividendos", DIVIDENDS, data["dividends"], DIVIDENDS_NOTE)
    if data["months"]:
        _table(wb, "10 % de dividendos", MONTHS, data["months"], MONTHS_NOTE)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
