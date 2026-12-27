"""Centro fiscal PRELIMINAR: resumen contable de ventas por ejercicio.

No calcula impuestos ni ganancia fiscal (plan 14.5): esas cifras exigen clasificación fiscal revisada
y costo actualizado. Muestra el resultado contable en la moneda original y, como referencia para el
contador, su equivalente en pesos con el FIX de Banxico de la fecha de cada operación.
"""

from bisect import bisect_right
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from modules.pricing.models import FxRate

from .models import CashEvent, LotDisposal, Transaction

MX = ZoneInfo("America/Mexico_City")
ZERO = Decimal(0)
CENT = Decimal("0.01")
FIX_MAX_GAP = 7  # días: margen para pedir el FIX anterior a un puente


def _easter(year: int) -> date:
    a, b, c = year % 19, year // 100, year % 100
    d, e = divmod(b, 4)
    g = (8 * b + 13) // 25
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    m = (32 + 2 * e + 2 * i - h - k) % 7
    n = (a + 11 * h + 19 * m) // 433
    month = (h + m - 7 * n + 90) // 25
    return date(year, month, (h + m - 7 * n + 33 * month + 19) % 32)


def _no_fix_day(day: date) -> bool:
    """Fines de semana y días inhábiles bancarios en México: Banxico no determina FIX."""
    if day.weekday() >= 5:
        return True
    y, easter = day.year, _easter(day.year)

    def monday(month, nth):
        first = date(y, month, 1)
        return first + timedelta(days=(7 - first.weekday()) % 7 + 7 * (nth - 1))

    holidays = {
        date(y, 1, 1), monday(2, 1), monday(3, 3), easter - timedelta(days=3), easter - timedelta(days=2),
        date(y, 5, 1), date(y, 9, 16), date(y, 11, 2), monday(11, 3), date(y, 12, 12), date(y, 12, 25),
    }  # fmt: skip
    if y % 6 == 2024 % 6:
        holidays.add(date(y, 10, 1))  # transmisión del Poder Ejecutivo
    return day in holidays


class FixRates:
    """FIX guardado por fecha; nunca consulta la red."""

    def __init__(self):
        rows = FxRate.objects.filter(base="USD", quote="MXN", provider="BANXICO_FIX").order_by("observed_at")
        by_day = {r.observed_at.astimezone(MX).date(): r.rate for r in rows}
        self.days, self.rates = list(by_day), list(by_day.values())

    def get(self, currency: str, moment):
        if currency == "MXN":
            return Decimal(1)
        found = self.find(currency, moment)
        return found and found[1]

    def find(self, currency: str, moment):
        """(día del FIX, tipo de cambio) que vale para ese momento, o None."""
        if currency != "USD":
            return None
        day = moment.astimezone(MX).date()
        i = bisect_right(self.days, day)
        if not i:
            return None
        # Un FIX anterior solo vale si en medio no hubo ningún día con FIX propio.
        gap = (self.days[i - 1] + timedelta(days=n + 1) for n in range((day - self.days[i - 1]).days))
        if not all(_no_fix_day(d) for d in gap):
            return None
        return self.days[i - 1], self.rates[i - 1]


def _in_mxn(sale, disposals, rates) -> dict:
    """Ingreso neto al FIX de la venta y costo al FIX de cada compra; None si falta alguno."""
    sold = rates.get(sale.currency, sale.executed_at)
    bought = [(d, rates.get(sale.currency, d.lot.transaction.executed_at)) for d in disposals]
    if sold is None or not bought or any(rate is None for _, rate in bought):
        return {"fx_sale": None, "net_proceeds_mxn": None, "cost_mxn": None, "result_mxn": None}
    net = (sum((d.net_proceeds for d in disposals), ZERO) * sold).quantize(CENT)
    cost = sum((d.cost_basis * rate for d, rate in bought), ZERO).quantize(CENT)
    return {"fx_sale": sold, "net_proceeds_mxn": net, "cost_mxn": cost, "result_mxn": net - cost}


def sales_for_year(user, year: int, account_id=None, account_ids=None):
    """Ventas confirmadas del ejercicio (año calendario en hora de México) con su costo asignado."""
    out = []
    qs = (
        Transaction.objects.filter(
            account__owner=user, operation=Transaction.Operation.SELL, status=Transaction.Status.CONFIRMED
        )
        .select_related("instrument", "account")
        .prefetch_related("instrument__identifiers")
    )
    if account_id is not None:
        qs = qs.filter(account_id=account_id)
    if account_ids is not None:
        qs = qs.filter(account_id__in=account_ids)
    rates = FixRates()
    for s in qs.order_by("executed_at", "id"):
        if s.executed_at.astimezone(MX).year != year:
            continue
        disposals = list(LotDisposal.objects.filter(sale=s).select_related("lot__transaction"))
        cost = sum((d.cost_basis for d in disposals), ZERO)
        net = sum((d.net_proceeds for d in disposals), ZERO)
        mxn = _in_mxn(s, disposals, rates)
        pending = [
            "clasificación fiscal",
            "tipo de cambio a MXN" if mxn["result_mxn"] is None else "confirmar qué tipo de cambio aplica",
            "costo fiscal actualizado",
        ]
        if s.origin == "MANUAL" and not hasattr(s, "import_match"):
            pending.append("conciliación con estado de cuenta")
        if s.origin == "SNAPSHOT":
            pending.append("precio y fecha estimados a partir del reporte XLSX")
        if LotDisposal.objects.filter(sale=s, lot__transaction__origin="SNAPSHOT").exists():
            pending.append("costo estimado a partir del reporte XLSX")
        if LotDisposal.objects.filter(sale=s, lot__transaction__origin="OPENING").exists():
            pending.append("costo de apertura sin fecha de adquisición (saldo inicial desde reporte)")
        out.append(
            {
                "id": s.id,
                "account": s.account.name,
                "account_id": s.account_id,
                "instrument": s.instrument.name,
                "ticker": next((i.value for i in s.instrument.identifiers.all() if i.kind == "TICKER"), ""),
                "executed_at": s.executed_at,
                "quantity": s.quantity,
                "gross_proceeds": s.quantity * s.price_per_unit,
                "fees": s.fees,
                "cost_basis_book": cost,
                "realized_pnl_book": net - cost,
                "currency": s.currency,
                "origin": s.origin,
                "tax_status": "fiscal_pendiente",
                "pending": pending,
                **mxn,
            }
        )
    return out


def _dividends(user, year: int, account_id=None, account_ids=None):
    qs = CashEvent.objects.filter(
        account__owner=user,
        status=Transaction.Status.CONFIRMED,
        kind__in=[CashEvent.Kind.DIVIDEND, CashEvent.Kind.WITHHOLDING],
    )
    if account_id is not None:
        qs = qs.filter(account_id=account_id)
    if account_ids is not None:
        qs = qs.filter(account_id__in=account_ids)
    return [e for e in qs.order_by("occurred_at", "id") if e.occurred_at.astimezone(MX).year == year]


def _mxn_summary(user, year, account_id, sales, account_ids=None) -> dict:
    """Totales en pesos; un total incompleto no se muestra."""
    rates = FixRates()
    missing = sum(1 for s in sales if s["result_mxn"] is None)
    events = [
        (e, rates.get(e.currency, e.occurred_at)) for e in _dividends(user, year, account_id, account_ids)
    ]
    missing_events = sum(1 for _, rate in events if rate is None)

    def total(key):
        return None if missing else str(sum((s[key] for s in sales), ZERO))

    def cash(kind):
        if missing_events:
            return None
        return str(sum((e.signed_amount * rate for e, rate in events if e.kind == kind), ZERO).quantize(CENT))

    estimated = [s for s in sales if any("estimad" in p or "apertura" in p for p in s["pending"])]
    documented = [s for s in sales if s not in estimated]

    def part(group):
        return None if missing else str(sum((s["result_mxn"] for s in group), ZERO))

    return {
        "result_documented": part(documented),
        "result_estimated": part(estimated),
        "documented_sales": len(documented),
        "net_proceeds": total("net_proceeds_mxn"),
        "cost": total("cost_mxn"),
        "result": total("result_mxn"),
        "dividends": cash(CashEvent.Kind.DIVIDEND),
        "withholding": cash(CashEvent.Kind.WITHHOLDING),
        "dividend_events": len(events),
        "missing_rates": missing + missing_events,
        "estimated_sales": len(estimated),
        "source": "FIX de Banxico de la fecha de cada operación",
    }


def needed_fix_dates(user, year: int, account_id=None) -> list:
    """Fechas cuyo tipo de cambio hace falta para el ejercicio y aún no está guardado."""
    rates = FixRates()
    moments = []
    sales = Transaction.objects.filter(
        account__owner=user,
        operation=Transaction.Operation.SELL,
        status=Transaction.Status.CONFIRMED,
        currency="USD",
    )
    if account_id is not None:
        sales = sales.filter(account_id=account_id)
    for s in sales:
        if s.executed_at.astimezone(MX).year != year:
            continue
        moments.append(s.executed_at)
        moments += [
            d.lot.transaction.executed_at
            for d in LotDisposal.objects.filter(sale=s).select_related("lot__transaction")
        ]
    moments += [e.occurred_at for e in _dividends(user, year, account_id) if e.currency == "USD"]
    return sorted({m.astimezone(MX).date() for m in moments if rates.get("USD", m) is None})


def year_summary(user, year: int, account_id=None, account_ids=None) -> dict:
    sales = sales_for_year(user, year, account_id, account_ids)
    by_cur = defaultdict(lambda: defaultdict(lambda: ZERO))
    for s in sales:
        t = by_cur[s["currency"]]
        t["gross_proceeds"] += s["gross_proceeds"]
        t["fees"] += s["fees"]
        t["cost_basis_book"] += s["cost_basis_book"]
        t["realized_pnl_book"] += s["realized_pnl_book"]
    unreconciled = sum(1 for s in sales if "conciliación con estado de cuenta" in s["pending"])
    return {
        "year": year,
        "sales_count": len(sales),
        "by_currency": {c: {k: str(v) for k, v in t.items()} for c, t in by_cur.items()},
        "tax_pending_count": len(sales),
        "unreconciled_manual_sales": unreconciled,
        "mxn": _mxn_summary(user, year, account_id, sales, account_ids),
        "warning": (
            "Resumen contable en moneda original. No es ganancia fiscal ni ISR; requiere "
            "revisión de un contador. El art. 129 de la LISR (criterio SAT 37/ISR/N) usa costo promedio "
            "actualizado, no FIFO; no todo ETF entra en él, y los dividendos extranjeros se acumulan aparte."
        ),
    }


def active_years(user) -> list[int]:
    """Ejercicios con alguna venta o dividendo."""
    sold = Transaction.objects.filter(
        account__owner=user, operation=Transaction.Operation.SELL, status=Transaction.Status.CONFIRMED
    ).values_list("executed_at", flat=True)
    paid = CashEvent.objects.filter(
        account__owner=user,
        status=Transaction.Status.CONFIRMED,
        kind__in=[CashEvent.Kind.DIVIDEND, CashEvent.Kind.WITHHOLDING],
    ).values_list("occurred_at", flat=True)
    return sorted({moment.astimezone(MX).year for moment in [*sold, *paid]})
