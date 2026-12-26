"""Dividendos: lo que pagaron tus acciones en los últimos 12 meses, a tus títulos de hoy (plan 7.6, «yield on cost»).

El dividendo por acción se deduce de los cierres guardados: el día ex-dividendo la razón entre el cierre ajustado y el
cierre cambia justo en dividendo / cierre anterior. Describe pagos pasados: no es un pronóstico ni una promesa.
"""

from collections import defaultdict
from datetime import timedelta
from decimal import Decimal
from itertools import pairwise

from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView

from modules.pricing.history_models import DailyClose
from modules.technical.models import TechnicalClose

from .dashboard import build_dashboard, report_dashboard
from .fiscal import MX
from .models import CashEvent, Transaction
from .report_lines import ticker_ids

ZERO = Decimal(0)
YEAR = timedelta(days=365)
SAME_WEEKDAY = timedelta(days=364)
MARGIN = timedelta(days=10)  # para tener el cierre anterior al primer día de la ventana
NOISE = Decimal("0.00002")  # redondeo de los precios del proveedor
SPLIT = Decimal("0.2")  # un salto así es un split a medio ajustar, no un dividendo


def _q(value, step="0.01"):
    return None if value is None else str(value.quantize(Decimal(step)))


def _series(instrument_id) -> list:
    """[(día, cierre, cierre ajustado)] del último año, de una sola tabla y proveedor: cada descarga ajusta su propia
    serie. Entre las que cubren el año completo gana la más reciente."""
    found = defaultdict(list)
    for model in (DailyClose, TechnicalClose):
        rows = model.objects.filter(instrument_id=instrument_id)
        last = rows.order_by("-date").values_list("date", flat=True).first()
        if last is None:
            continue
        for provider, day, close, adjusted in (
            rows.filter(date__gte=last - YEAR - MARGIN)
            .order_by("date")
            .values_list("provider", "date", "close", "adj_close")
        ):
            found[model, provider].append((day, close, adjusted))

    def quality(serie):
        full = serie[0][0] <= serie[-1][0] - YEAR and all(r[2] for r in serie)
        return full, serie[-1][0], sum(r[2] is not None for r in serie)

    return max(found.values(), key=quality, default=[])


def trailing_dividends(instrument_id) -> dict:
    """{'reason', 'as_of', 'per_share', 'payments', 'last_ex', 'history'}: pagos con fecha ex-dividendo en los últimos
    365 días. `history` es [(día, importe por acción)]."""
    rows = _series(instrument_id)
    out = {
        "reason": None,
        "as_of": rows[-1][0] if rows else None,
        "per_share": None,
        "payments": 0,
        "last_ex": None,
        "history": [],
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
            out["history"].append((day, close * drop))
    return out | {"per_share": total}


def _calendar(rows, today) -> list:
    """Los pagos del último año, repetidos un año después en la misma semana. No son anuncios.

    Cada uno usa el importe por acción del pago más reciente: si la empresa lo subió o lo bajó, es el que sigue.
    Se quedan fuera los que ya habrían pasado si los cierres guardados son viejos."""
    months = defaultdict(list)
    for r in rows:
        latest = r["history"][-1][1]
        for day, _ in r["history"]:
            expected = day + SAME_WEEKDAY
            if expected >= today:
                months[expected.strftime("%Y-%m")].append((expected, r["ticker"], latest * r["quantity"]))
    return [
        {
            "month": month,
            "income": _q(sum((income for *_, income in found), ZERO)),
            "payments": [
                {"ticker": ticker, "around": day, "income": _q(income)}
                for day, ticker, income in sorted(found)
            ],
        }
        for month, found in sorted(months.items())
    ]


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


def dividend_income(user, currency: str = "USD", today=None) -> dict:
    today = today or timezone.now().astimezone(MX).date()
    data = report_dashboard(user) or build_dashboard(user)
    positions = [p for p in data["positions"] if p["currency"] == currency and Decimal(p["quantity"]) > 0]
    found, rows = ticker_ids(), []
    for p in positions:
        ids = found.get(p["ticker"].upper(), set())
        info = trailing_dividends(next(iter(ids))) if len(ids) == 1 else {"reason": "el símbolo no es único"}
        per_share = info.get("per_share")
        income = None if per_share is None else per_share * Decimal(p["quantity"])
        cost, value = (None if p[k] is None else Decimal(p[k]) for k in ("cost_basis", "market_value"))
        rows.append(
            info
            | {"ticker": p["ticker"], "quantity": Decimal(p["quantity"]), "income": income}
            | {"cost": cost, "value": value}
        )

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
        "calendar": _calendar(payers, today),
        "without_dividends": [r["ticker"] for r in known if not r["income"]],
        "not_evaluable": [
            {"ticker": r["ticker"], "reason": r["reason"]} for r in rows if r["income"] is None
        ],
        "collected": _collected(user, currency),
    }


class DividendIncomeView(APIView):
    def get(self, request):
        return Response(dividend_income(request.user))
