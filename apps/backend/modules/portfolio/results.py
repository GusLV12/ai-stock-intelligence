"""Cuánto has ganado con cada acción, según el libro: ventas, lo que sigues teniendo y dividendos netos.

Todo en la moneda original y con el costo contable FIFO, comisiones incluidas. No es la ganancia fiscal.
"""

from collections import defaultdict
from decimal import Decimal

from rest_framework.response import Response
from rest_framework.views import APIView

from modules.instruments.models import Instrument, InstrumentIdentifier

from .api import _positions_for
from .contributed import contributed, public
from .ledger_price import LedgerPrices
from .models import CashEvent, TaxLot, Transaction
from .stock_benchmark import index_gains, same_day_change

ZERO = Decimal(0)
CENT = Decimal("0.01")
CONFIRMED = Transaction.Status.CONFIRMED
ESTIMATED = (Transaction.Origin.OPENING, Transaction.Origin.SNAPSHOT)
PARTS = ("realized", "unrealized", "dividends", "total", "bought", "compared", "index", "versus")


def _pct(total, bought):
    return None if total is None or not bought else total / bought * 100


def _rows(user, fund: dict) -> list[dict]:
    """Una fila por emisora y moneda, sin redondear y sumando todas las cuentas. `fund`: de `index_gains`."""
    found = defaultdict(
        lambda: {"quantity": ZERO, "cost": ZERO, "realized": ZERO, "dividends": ZERO, "bought": ZERO}
    )
    prices, quotes = LedgerPrices(user), defaultdict(list)
    instruments = Instrument.objects.in_bulk()
    for p in _positions_for(user):
        if p["quantity"] > 0:
            quote = prices.of(instruments[p["instrument"]], p["account"])
            quotes[p["instrument"], p["currency"]].append((p["quantity"], quote))
        row = found[p["instrument"], p["currency"]]
        row["quantity"] += p["quantity"]
        row["cost"] += p["cost_basis"]
        row["realized"] += p["realized_pnl"]
    for lot in TaxLot.objects.filter(account__owner=user, transaction__status=CONFIRMED):
        found[lot.instrument_id, lot.currency]["bought"] += lot.total_cost
    for event in CashEvent.objects.filter(
        account__owner=user, status=CONFIRMED, kind__in=(CashEvent.Kind.DIVIDEND, CashEvent.Kind.WITHHOLDING)
    ):
        found[event.instrument_id, event.currency]["dividends"] += event.signed_amount
    estimated = set(
        Transaction.objects.filter(account__owner=user, status=CONFIRMED, origin__in=ESTIMATED)
        .order_by()
        .values_list("instrument_id", flat=True)
    )
    tickers = dict(InstrumentIdentifier.objects.filter(kind="TICKER").values_list("instrument_id", "value"))
    change, without = same_day_change(user, prices, instruments, fund["as_of"])
    out = []
    for (pk, currency), row in found.items():
        if not row["bought"] and not row["dividends"]:
            continue  # todo lo suyo está revertido
        held = row["quantity"] > 0
        own = quotes[pk, currency]
        reason = next((q.reason for _, q in own if q.reason), None)
        price = own[0][1].observed if own else None
        value = None if reason else sum((n * q.price for n, q in own), ZERO)
        unrealized = ZERO if not held else None if value is None else value - row["cost"]
        total = None if unrealized is None else row["realized"] + unrealized + row["dividends"]
        index = fund["gains"].get(pk) if currency == "USD" else None
        # Lo que habías ganado al cierre del último día del fondo: es lo que se le compara, no la ganancia de hoy.
        compared = None if total is None or index is None else total + change[pk]
        out.append(
            row
            | {
                "instrument": pk,
                "currency": currency,
                "ticker": tickers.get(pk, instruments[pk].name),
                "held": held,
                "price_at": price.observed_at if price else None,
                "split": reason if price else None,
                "unrealized": unrealized,
                "total": total,
                "index": index,
                "compared": compared,
                "versus": None if compared is None else compared - index,
                "other_day": currency == "USD" and pk in without,
                "estimated": pk in estimated,
            }
        )
    return out


def _public(row: dict) -> dict:
    money = {key: None if row[key] is None else str(row[key].quantize(CENT)) for key in PARTS}
    pct = _pct(row["total"], row["bought"])
    return money | {"total_pct": None if pct is None else str(pct.quantize(CENT))}


def _issuer(row: dict) -> dict:
    return _public(row) | {
        key: row[key] for key in ("instrument", "ticker", "currency", "held", "estimated", "price_at")
    }


def stock_results(user) -> dict:
    """{moneda: {totals, rows, unpriced, splits, price_at, money, fund}}, de mayor a menor ganancia."""
    by_currency, fund = defaultdict(list), index_gains(user)
    for row in _rows(user, fund):
        by_currency[row["currency"]].append(row)
    out, money = {}, contributed(user)
    for currency, rows in by_currency.items():
        rows.sort(key=lambda r: (r["total"] is None, -(r["total"] or ZERO), r["ticker"]))
        # Sin el precio de una posición no hay total: nunca uno parcial.
        totals = {
            key: None if any(r[key] is None for r in rows) else sum((r[key] for r in rows), ZERO)
            for key in PARTS
        }
        out[currency] = {
            "totals": _public(totals),
            "rows": [_issuer(r) for r in rows],
            "unpriced": [r["ticker"] for r in rows if r["total"] is None and not r["split"]],
            # Tienen precio, pero no se puede usar con los títulos del libro.
            "splits": [{"ticker": r["ticker"], "reason": r["split"]} for r in rows if r["split"]],
            "price_at": min((r["price_at"] for r in rows if r["price_at"]), default=None),
            "money": public(money.get(currency), totals["total"]),
            "fund": {k: fund[k] for k in ("ticker", "as_of", "reason")}
            | {"other_day": [r["ticker"] for r in rows if r["other_day"] and r["versus"] is not None]}
            if currency == "USD"
            else None,
        }
    return out


def issuer_result(user, instrument) -> dict | None:
    """El resultado de una emisora, para su ficha."""
    fund = index_gains(user)
    found = next((_issuer(r) for r in _rows(user, fund) if r["instrument"] == instrument.id), None)
    return found and found | {"fund": fund["ticker"], "fund_at": fund["as_of"]}


class StockResultsView(APIView):
    def get(self, request):
        return Response({"by_currency": stock_results(request.user)})
