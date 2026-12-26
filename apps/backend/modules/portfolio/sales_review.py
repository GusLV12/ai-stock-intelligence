"""Qué dicen en conjunto tus ventas: cuántas ganaron, cuánto en promedio, cuánto tiempo tuviste los títulos y cuánto
valdrían hoy si no los hubieras vendido.

El intermediario parte una orden en varias ejecuciones: aquí una venta es todo lo vendido de una emisora en un día y
una cuenta. Usa el costo contable FIFO con comisiones. Describe el pasado; no dice qué conviene hacer.
"""

from bisect import bisect_right
from collections import defaultdict
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView

from modules.instruments.models import InstrumentIdentifier

from .models import LotDisposal, Transaction

MX = ZoneInfo("America/Mexico_City")
ZERO, CENT = Decimal(0), Decimal("0.01")
ESTIMATED = (Transaction.Origin.OPENING, Transaction.Origin.SNAPSHOT)
CLOSE_GAP = 7  # días que puede tener un cierre para representar a su fecha
MAX_BARS = 2000


def _day(moment):
    return moment.astimezone(MX).date()


def _q(value):
    return None if value is None else str(value.quantize(CENT))


def _mean(values):
    values = list(values)
    return sum(values, ZERO) / len(values) if values else None


def _group(user) -> list[dict]:
    """Una fila por cuenta, emisora, moneda y día de venta, sin redondear."""
    found = {}
    disposals = LotDisposal.objects.filter(
        sale__account__owner=user, sale__status=Transaction.Status.CONFIRMED
    ).select_related("sale", "lot__transaction")
    for d in disposals.order_by("sale__executed_at", "id"):
        sale, bought = d.sale, d.lot.transaction
        day = _day(sale.executed_at)
        row = found.setdefault(
            (sale.account_id, sale.instrument_id, sale.currency, day),
            {
                "instrument": sale.instrument_id, "currency": sale.currency, "day": day, "fills": defaultdict(lambda: ZERO),
                "quantity": ZERO, "cost": ZERO, "net": ZERO, "day_units": ZERO, "estimated": False, "days_known": True,
            },
        )  # fmt: skip
        row["quantity"] += d.quantity
        row["fills"][sale.price_per_unit] += d.quantity
        row["cost"] += d.cost_basis
        row["net"] += d.net_proceeds
        row["day_units"] += d.quantity * (day - _day(bought.executed_at)).days
        row["estimated"] |= sale.origin in ESTIMATED or bought.origin in ESTIMATED
        # La fecha de un saldo de apertura o de un estimado no es la de la compra: con ella no se cuentan días.
        row["days_known"] &= sale.origin not in ESTIMATED and bought.origin not in ESTIMATED
    return list(found.values())


def _today_values(rows) -> None:
    """Añade a cada venta lo que valdrían hoy sus títulos con el último cierre guardado, o None si no se puede saber."""
    # Al importar el módulo habría un ciclo: Técnico usa las posiciones del portafolio.
    from modules.technical.api import _bulk_bars_for
    from modules.technical.split_view import trade_split_ratio

    bars = _bulk_bars_for({r["instrument"] for r in rows}, MAX_BARS, closes_only=True)
    today = timezone.localdate()
    for row in rows:
        row["today"] = row["today_date"] = None
        closes = bars[row["instrument"]][0]
        dates = [b["date"] for b in closes]
        i = bisect_right(dates, row["day"])
        if not i or (row["day"] - dates[i - 1]).days > CLOSE_GAP or (today - dates[-1]).days > CLOSE_GAP:
            continue
        # Los cierres están en la base actual: si hubo un split después de vender, los títulos se convierten.
        then, titles = Decimal(str(closes[i - 1]["close"])), ZERO
        for price, quantity in row["fills"].items():
            ratio = trade_split_ratio(price, then) if price > 0 and then > 0 else None
            if ratio is None:
                break
            titles += quantity * ratio
        else:
            row["today"] = titles * Decimal(str(closes[-1]["close"]))
            row["today_date"] = dates[-1]


def _side(rows) -> dict:
    """Promedios de las ventas ganadoras o de las perdedoras."""
    held = [r["days"] for r in rows if r["days"] is not None]
    return {
        "count": len(rows),
        "total": _q(sum((r["result"] for r in rows), ZERO)),
        "average": _q(_mean(r["result"] for r in rows)),
        "average_pct": _q(_mean(r["pct"] for r in rows if r["pct"] is not None)),
        "average_days": None if not held else round(_mean(held)),
        "days_from": len(held),
    }


def _summary(rows) -> dict:
    won, lost = [r for r in rows if r["result"] > 0], [r for r in rows if r["result"] < 0]
    known = [r for r in rows if r["today"] is not None]
    after = [r["today"] - r["net"] for r in known]
    return {
        "count": len(rows),
        "result": _q(sum((r["result"] for r in rows), ZERO)),
        "won_pct": _q(Decimal(len(won)) / len(rows) * 100),
        "won": _side(won),
        "lost": _side(lost),
        "estimated": sum(r["estimated"] for r in rows),
        "after": {
            "count": len(known),
            "rose": sum(d > 0 for d in after),
            "fell": sum(d < 0 for d in after),
            # Solo de las ventas comparables: la pantalla dice siempre cuántas son y cuáles faltan.
            "difference": _q(sum(after, ZERO)) if known else None,
            "missing": sorted({r["ticker"] for r in rows if r["today"] is None}),
            "date": min((r["today_date"] for r in known), default=None),
        },
    }


def _public(row) -> dict:
    return {
        "ticker": row["ticker"],
        "date": row["day"],
        "quantity": format(row["quantity"].normalize(), "f"),
        "net": _q(row["net"]),
        "result": _q(row["result"]),
        "result_pct": _q(row["pct"]),
        "days": row["days"],
        "today": _q(row["today"]),
        "after": None if row["today"] is None else _q(row["today"] - row["net"]),
        "estimated": row["estimated"],
    }


def sales_review(user) -> dict:
    """{moneda: {summary, rows}}, con la venta más reciente primero."""
    rows = _group(user)
    if not rows:
        return {}
    tickers = dict(InstrumentIdentifier.objects.filter(kind="TICKER").values_list("instrument_id", "value"))
    _today_values(rows)
    by_currency = defaultdict(list)
    for row in rows:
        row["ticker"] = tickers.get(row["instrument"], str(row["instrument"]))
        row["result"] = row["net"] - row["cost"]
        row["pct"] = row["result"] / row["cost"] * 100 if row["cost"] else None
        row["days"] = (
            round(row["day_units"] / row["quantity"]) if row["days_known"] and row["quantity"] else None
        )
        by_currency[row["currency"]].append(row)
    return {
        currency: {
            "summary": _summary(mine),
            "rows": [_public(r) for r in sorted(mine, key=lambda r: (r["day"], r["ticker"]), reverse=True)],
        }
        for currency, mine in by_currency.items()
    }


class SalesReviewView(APIView):
    def get(self, request):
        return Response({"by_currency": sales_review(request.user)})
