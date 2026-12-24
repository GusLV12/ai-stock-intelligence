"""Dividendos: lo que pagaron tus acciones en los últimos 12 meses, a tus títulos de hoy (plan 7.6, «yield on cost»).

El dividendo por acción se deduce de los cierres guardados: el día ex-dividendo la razón entre el cierre ajustado y el
cierre cambia justo en dividendo / cierre anterior. Describe pagos pasados: no es un pronóstico ni una promesa.
"""

from collections import defaultdict
from datetime import timedelta
from decimal import Decimal
from itertools import pairwise

from rest_framework.response import Response
from rest_framework.views import APIView

from modules.pricing.history_models import DailyClose

from .dashboard import build_dashboard, report_dashboard
from .fiscal import MX
from .models import CashEvent, Transaction
from .report_lines import ticker_ids

ZERO = Decimal(0)
YEAR = timedelta(days=365)
MARGIN = timedelta(days=10)  # para tener el cierre anterior al primer día de la ventana
NOISE = Decimal("0.00002")  # redondeo de los precios del proveedor
SPLIT = Decimal("0.2")  # un salto así es un split a medio ajustar, no un dividendo


def _q(value, step="0.01"):
    return None if value is None else str(value.quantize(Decimal(step)))


def _series(instrument_id) -> list:
    """[(día, cierre, cierre ajustado)] del último año, del proveedor con más cierres ajustados."""
    rows = DailyClose.objects.filter(instrument_id=instrument_id)
    last = rows.order_by("-date").values_list("date", flat=True).first()
    if last is None:
        return []
    by_provider = defaultdict(list)
    for provider, day, close, adjusted in (
        rows.filter(date__gte=last - YEAR - MARGIN)
        .order_by("date")
        .values_list("provider", "date", "close", "adj_close")
    ):
        by_provider[provider].append((day, close, adjusted))
    return max(by_provider.values(), key=lambda serie: sum(r[2] is not None for r in serie))


def trailing_dividends(instrument_id) -> dict:
    """{'reason', 'as_of', 'per_share', 'payments', 'last_ex'}: pagos con fecha ex-dividendo en los últimos 365 días."""
    rows = _series(instrument_id)
    out = {
        "reason": None,
        "as_of": rows[-1][0] if rows else None,
        "per_share": None,
        "payments": 0,
        "last_ex": None,
    }
    if not rows or rows[0][0] > rows[-1][0] - YEAR:
        return out | {"reason": "falta un año de cierres"}
    if any(not adjusted for _, _, adjusted in rows):
        return out | {"reason": "faltan cierres ajustados"}
    total, start = ZERO, rows[-1][0] - YEAR
    for (_, close, adjusted), (day, next_close, next_adjusted) in pairwise(rows):
        drop = 1 - (adjusted / close) / (next_adjusted / next_close)
        if abs(drop) >= SPLIT:
            return out | {"reason": "hay un split sin ajustar en sus cierres"}
        # Una caída negativa es la frontera entre dos descargas: no es un pago.
        if day > start and drop > NOISE:
            total += close * drop
            out["payments"] += 1
            out["last_ex"] = day
    return out | {"per_share": total}


def _collected(user, currency) -> list:
    """Dividendos cobrados y retenidos por año, según el libro."""
    years = defaultdict(lambda: [ZERO, ZERO])
    kinds = (CashEvent.Kind.DIVIDEND, CashEvent.Kind.WITHHOLDING)
    for event in CashEvent.objects.filter(
        account__owner=user, currency=currency, status=Transaction.Status.CONFIRMED, kind__in=kinds
    ):
        years[event.occurred_at.astimezone(MX).year][kinds.index(event.kind)] += event.amount
    return [
        {"year": year, "gross": _q(gross), "withheld": _q(held), "net": _q(gross - held)}
        for year, (gross, held) in sorted(years.items(), reverse=True)
    ]


def dividend_income(user, currency: str = "USD") -> dict:
    data = report_dashboard(user) or build_dashboard(user)
    positions = [p for p in data["positions"] if p["currency"] == currency and Decimal(p["quantity"]) > 0]
    found, rows = ticker_ids(), []
    for p in positions:
        ids = found.get(p["ticker"].upper(), set())
        info = trailing_dividends(next(iter(ids))) if len(ids) == 1 else {"reason": "el símbolo no es único"}
        per_share = info.get("per_share")
        income = None if per_share is None else per_share * Decimal(p["quantity"])
        cost, value = (None if p[k] is None else Decimal(p[k]) for k in ("cost_basis", "market_value"))
        rows.append(info | {"ticker": p["ticker"], "income": income, "cost": cost, "value": value})

    def pct(rows, key):
        """Sin todas las cifras no hay porcentaje: nunca uno parcial."""
        if not rows or any(r["income"] is None or r[key] is None for r in rows):
            return None
        base = sum((r[key] for r in rows), ZERO)
        return _q(sum((r["income"] for r in rows), ZERO) / base * 100) if base > 0 else None

    known = [r for r in rows if r["income"] is not None]
    payers = sorted((r for r in known if r["income"] > 0), key=lambda r: -r["income"])
    return {
        "currency": currency,
        "as_of": min((r["as_of"] for r in known), default=None),
        "income": _q(sum((r["income"] for r in known), ZERO)) if known else None,
        "yield_on_cost_pct": pct(rows, "cost"),
        "yield_pct": pct(rows, "value"),
        "payers": [
            {
                "ticker": r["ticker"],
                "per_share": _q(r["per_share"], "0.001"),
                "payments": r["payments"],
                "last_ex": r["last_ex"],
                "income": _q(r["income"]),
                "yield_on_cost_pct": pct([r], "cost"),
                "yield_pct": pct([r], "value"),
            }
            for r in payers
        ],
        "without_dividends": [r["ticker"] for r in known if not r["income"]],
        "not_evaluable": [
            {"ticker": r["ticker"], "reason": r["reason"]} for r in rows if r["income"] is None
        ],
        "collected": _collected(user, currency),
    }


class DividendIncomeView(APIView):
    def get(self, request):
        return Response(dividend_income(request.user))
