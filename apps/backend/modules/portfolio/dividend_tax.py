"""Dividendos extranjeros por mes de cobro y el 10 % adicional del art. 142, fracción V, de la LISR. Es REFERENCIA.

* Base: lo cobrado en el mes menos la retención del otro país, sumando todas las cuentas.
* Tipo de cambio: el publicado en el DOF el día anterior, igual que en `average_cost.py`.
* Fecha límite: el día 17 del mes siguiente al cobro.

No es todo el impuesto: esos dividendos también se acumulan en la declaración anual. La app no sabe si ya se pagó, y no
calcula recargos. Solo cuenta lo cobrado en otra moneda: un dividendo en pesos sigue otro camino.

Si falta un tipo de cambio, ese mes y los totales que lo incluyen no tienen cifra."""

from decimal import Decimal

from django.utils import timezone

from modules.instruments.models import Instrument

from .average_cost import _Data, _month
from .fiscal import CENT, MX, ZERO
from .models import CashEvent, Transaction

RATE = Decimal("0.10")
DUE_DAY = 17


def _due(month):
    return month.replace(year=month.year + month.month // 12, month=month.month % 12 + 1, day=DUE_DAY)


def _sum(rows, key):
    """La suma, o None si a algún mes le falta la cifra: nunca un total parcial."""
    values = [r[key] for r in rows]
    return None if None in values else sum(values, ZERO)


def dividend_tax(user, today=None) -> dict:
    today = today or timezone.now().astimezone(MX).date()
    data, months = _Data(), {}
    events = (
        CashEvent.objects.filter(
            account__owner=user,
            status=Transaction.Status.CONFIRMED,
            kind__in=[CashEvent.Kind.DIVIDEND, CashEvent.Kind.WITHHOLDING],
        )
        .exclude(currency="MXN")
        .select_related("instrument")
        .prefetch_related("instrument__identifiers")
    )
    for e in events.order_by("occurred_at", "id"):
        day = e.occurred_at.astimezone(MX).date()
        found = months.setdefault(_month(day), {"parts": [], "tickers": set(), "funds": set()})
        rate = data.rate(e.currency, day)
        found["parts"].append(None if rate is None else e.signed_amount * rate)
        if e.instrument:
            ticker = next(
                (i.value for i in e.instrument.identifiers.all() if i.kind == "TICKER"), e.instrument.name
            )
            found["tickers"].add(ticker)
            if e.instrument.asset_class == Instrument.AssetClass.ETF:
                found["funds"].add(ticker)
    rows = []
    for month, found in sorted(months.items()):
        known = None not in found["parts"]
        net = sum(found["parts"], ZERO).quantize(CENT) if known else None
        rows.append(
            {
                "month": month,
                "year": month.year,
                "tickers": sorted(found["tickers"]),
                "net_mxn": net,
                "tax_mxn": None if net is None else (max(net, ZERO) * RATE).quantize(CENT),
                "due": _due(month),
            }
        )
    current = [r for r in rows if r["year"] == today.year]
    before = [r for r in rows if r["year"] < today.year]
    upcoming = [r for r in rows if r["due"] >= today]
    return {
        "year": today.year,
        "rows": rows,
        "current_mxn": _sum(current, "tax_mxn"),
        "before_mxn": _sum(before, "tax_mxn"),
        "total_mxn": _sum(rows, "tax_mxn"),
        "next": upcoming[0] if upcoming else None,
        "funds": sorted(set().union(*(m["funds"] for m in months.values()))),
        "missing_fix": sorted(data.missing_fix),
    }
