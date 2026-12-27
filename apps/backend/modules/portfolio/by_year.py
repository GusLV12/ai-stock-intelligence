"""Año por año: cuánto metiste, compraste, vendiste y cobraste, qué pagaste de comisiones y cómo te fue.

El dinero sale del libro, con el día de México. El resultado y los rendimientos son los de la evolución de tus acciones
(`history.py`), que termina en el último movimiento documentado: puede no cubrir el año completo y siempre se dice hasta
qué día llega. Las ventas usan el costo contable FIFO; no es la ganancia fiscal.
"""

from collections import defaultdict

from rest_framework.response import Response
from rest_framework.views import APIView

from .fiscal import CENT, MX, ZERO
from .history import value_history
from .models import CashEvent, LotDisposal, Transaction

MONEY = ("deposits", "withdrawals", "bought", "sold", "dividends", "fees", "realized")
ESTIMATED = (Transaction.Origin.OPENING, Transaction.Origin.SNAPSHOT)


def by_year(user) -> dict:
    """{moneda: {años: {concepto: importe}}}, sin redondear. `estimated` cuenta operaciones sin fecha ni precio reales."""
    out = defaultdict(lambda: defaultdict(lambda: dict.fromkeys(MONEY, ZERO) | {"estimated": 0}))
    confirmed = Transaction.Status.CONFIRMED

    def year(currency, moment):
        return out[currency][moment.astimezone(MX).year]

    for e in CashEvent.objects.filter(account__owner=user, status=confirmed):
        row = year(e.currency, e.occurred_at)
        if e.kind == CashEvent.Kind.DEPOSIT:
            row["deposits"] += e.amount
        elif e.kind == CashEvent.Kind.WITHDRAWAL:
            row["withdrawals"] += e.amount
        else:  # dividendo, o su retención en negativo
            row["dividends"] += e.signed_amount
    for t in Transaction.objects.filter(account__owner=user, status=confirmed):
        row = year(t.currency, t.executed_at)
        if t.origin == Transaction.Origin.OPENING:
            row["estimated"] += 1  # un saldo de apertura no es una compra de ese año
            continue
        row["estimated"] += t.origin in ESTIMATED
        row["bought" if t.operation == Transaction.Operation.BUY else "sold"] += t.quantity * t.price_per_unit
        row["fees"] += t.fees
    for d in LotDisposal.objects.filter(sale__account__owner=user, sale__status=confirmed).select_related(
        "sale"
    ):
        year(d.sale.currency, d.sale.executed_at)["realized"] += d.realized_pnl
    return out


class ByYearView(APIView):
    def get(self, request):
        history = value_history(request.user)
        documented = history.get("documented") or {}
        monthly = documented.get("monthly") or {}
        measured = {y["year"]: y for y in monthly.get("years", [])}
        data = {}
        for currency, years in by_year(request.user).items():
            own = currency == history.get("currency")
            rows = []
            for number in sorted(set(years) | (set(measured) if own else set()), reverse=True):
                row = years[number]
                found = measured.get(number) if own else None
                rows.append(
                    {"year": number, "estimated": row["estimated"]}
                    | {k: str(row[k].quantize(CENT)) for k in MONEY}
                    | {"net": str((row["deposits"] - row["withdrawals"]).quantize(CENT))}
                    | {k: found and found[k] for k in ("gain", "twr_pct", "index_pct")}
                )
            data[currency] = {
                "years": rows,
                "from": documented.get("from") if own and measured else None,
                "to": documented.get("to") if own and measured else None,
                "pending": (documented.get("from_pdf") or {}).get("count", 0) if own else 0,
            }
        return Response(data)
