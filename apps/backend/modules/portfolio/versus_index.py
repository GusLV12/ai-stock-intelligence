"""«Yo contra el S&P 500»: tu ventaja por año y por emisora, cada compra contra el índice y una parte fija en él.

* Año: cada parte de un lote cuenta desde el cierre del año anterior (o desde su compra) hasta que se vendió, hasta el
  cierre del año o hasta hoy. El mismo importe entra y sale del fondo en esas fechas. Tu ganancia de los años suma la
  total; la del fondo casi, porque cada año vuelve a empezar con lo que valían tus acciones y no con lo que valía el fondo.
* Compras: cuánto cambió la acción después de 1, 3 y 6 meses menos lo que cambió el fondo, aunque ya la hayas vendido.

Solo usa cierres guardados. Describe el pasado: no dice qué conviene comprar.
"""

from bisect import bisect_right
from collections import defaultdict
from datetime import date
from decimal import Decimal
from statistics import median

from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView

from modules.accounts.models import InvestmentAccount
from modules.instruments.models import Instrument, InstrumentIdentifier

from .benchmark import FUNDS, fund_prices
from .history import _day, value_history
from .ledger_price import LedgerPrices
from .market_adjusted import SHARES
from .models import CashEvent, LotDisposal, StockSplit, TaxLot, Transaction
from .results import stock_results
from .stock_benchmark import GAP, same_day_change

ZERO, CENT = Decimal(0), Decimal("0.01")
CONFIRMED = Transaction.Status.CONFIRMED
UNDATED = (Transaction.Origin.OPENING, Transaction.Origin.SNAPSHOT)
MONTHS = (1, 3, 6)
KINDS = ("first", "below", "above")
MAX_BARS = 2000


def _q(value):
    return None if value is None else str(value.quantize(CENT))


def _tickers() -> dict:
    return dict(InstrumentIdentifier.objects.filter(kind="TICKER").values_list("instrument_id", "value"))


def _split_after(user) -> dict:
    """{emisora: día de su último split registrado}. Los títulos del libro ya están en la base nueva: con cierres
    anteriores a ese día, las dos bases se mezclarían."""
    out = {}
    for split in StockSplit.objects.filter(account__owner=user, status=CONFIRMED).order_by("effective_at"):
        out[split.instrument_id] = _day(split.effective_at)
    return out


class _Closes:
    """Cierre de cada emisora en una fecha, en la base de precio de hoy."""

    def __init__(self, ids, splits):
        from modules.technical.api import _bulk_bars_for  # Técnico usa las posiciones del portafolio

        self.rows = {
            pk: ([b["date"] for b in bars], [Decimal(str(b["close"])) for b in bars])
            for pk, (bars, _) in _bulk_bars_for(ids, MAX_BARS, closes_only=True).items()
        }
        for pk, day in splits.items():
            if pk in self.rows and self.rows[pk][0] and self.rows[pk][0][-1] < day:
                self.rows[pk] = [], []

    def mark(self, instrument, day):
        """(día del cierre, cierre) del último cierre hasta ese día, si no es demasiado viejo."""
        dates, closes = self.rows[instrument]
        i = bisect_right(dates, day)
        return (dates[i - 1], closes[i - 1]) if i and (day - dates[i - 1]).days <= GAP else (None, None)

    def at(self, instrument, day):
        return self.mark(instrument, day)[1]


def _parts(user, closes: _Closes) -> list[tuple]:
    """(emisora, títulos en la base de hoy, día de compra, costo, día de venta o None, ingreso, cuenta). Títulos None si
    no se pueden poner en esa base."""
    from modules.technical.split_view import trade_split_ratio

    sold, out = defaultdict(list), []
    for d in LotDisposal.objects.filter(sale__account__owner=user, sale__status=CONFIRMED).select_related(
        "sale"
    ):
        sold[d.lot_id].append(d)
    for lot in TaxLot.objects.filter(
        account__owner=user, transaction__status=CONFIRMED, currency="USD"
    ).select_related("transaction"):
        bought, left = _day(lot.acquired_at), lot.total_cost
        for d in sold[lot.id]:
            day = _day(d.sale.executed_at)
            close = closes.at(lot.instrument_id, day)
            ratio = (
                trade_split_ratio(d.sale.price_per_unit, close) if close and d.sale.price_per_unit else None
            )
            units = None if ratio is None else d.quantity * ratio
            out.append((lot.instrument_id, units, bought, d.cost_basis, day, d.net_proceeds, lot.account_id))
            left -= d.cost_basis
        if lot.quantity_remaining > 0:
            out.append((lot.instrument_id, lot.quantity_remaining, bought, left, None, None, lot.account_id))
    return out


def by_year(user, today: date) -> dict:
    """El año en curso termina en el último cierre del fondo, también para tus acciones.

    {años: [{year, own, index, versus, rows: {emisora: ventaja}, missing}], reason}."""
    lots = TaxLot.objects.filter(account__owner=user, transaction__status=CONFIRMED, currency="USD")
    if lots.filter(transaction__origin=Transaction.Origin.OPENING).exists():
        return {"years": [], "reason": "hay un saldo de apertura y no se sabe cuándo se compró"}
    ids = set(lots.values_list("instrument_id", flat=True))
    if not ids:
        return {"years": [], "reason": "tu libro no tiene compras en dólares"}
    closes = _Closes(ids, _split_after(user))
    parts = _parts(user, closes)
    first = min(p[2] for p in parts).year
    # Lo que se tenía al acabar un año se valora con su último cierre: el fondo se mira ese mismo día, no el 31.
    marks = {}
    for end in (date(y, 12, 31) for y in range(first, today.year)):
        for instrument, _, bought, _, sold_at, _, _ in parts:
            if bought <= end and (sold_at is None or sold_at > end):
                marks[instrument, bought, end] = max(bought, closes.mark(instrument, end)[0] or end)
    days = sorted({p[2] for p in parts} | {p[4] for p in parts if p[4]} | {today, *marks.values()})
    _, prices, as_of = fund_prices(days, GAP)
    if prices is None:
        return {"years": [], "reason": f"faltan cierres de {FUNDS[0]} desde tu primera compra"}
    fund = dict(zip(days, prices, strict=True))
    held = Instrument.objects.in_bulk({p[0] for p in parts if p[4] is None})
    prices = LedgerPrices(user)
    now = {(p[6], p[0]): prices.of(held[p[0]], p[6]) for p in parts if p[4] is None}
    # Con un split sin registrar, los títulos del libro no sirven con los cierres de hoy, que ya están divididos.
    parts = [
        (p[0], None, *p[2:]) if p[4] is None and (q := now[p[6], p[0]]).observed and q.reason else p
        for p in parts
    ]
    paid = defaultdict(lambda: ZERO)
    for e in CashEvent.objects.filter(
        account__owner=user,
        status=CONFIRMED,
        currency="USD",
        kind__in=(CashEvent.Kind.DIVIDEND, CashEvent.Kind.WITHHOLDING),
    ):
        paid[_day(e.occurred_at).year, e.instrument_id] += e.signed_amount

    def worth(units, account, instrument, day):
        price = now[account, instrument].price if day == today else closes.at(instrument, day)
        return None if units is None or price is None else units * price

    change, _ = same_day_change(user, prices, Instrument.objects.in_bulk(ids), as_of)
    out = []
    for year in range(first, today.year + 1):
        before, last = date(year - 1, 12, 31), today if year == today.year else date(year, 12, 31)
        own, index, missing = defaultdict(lambda: ZERO), defaultdict(lambda: ZERO), set()
        for instrument, units, bought, cost, sold_at, net, account in parts:
            if bought > last or (sold_at and sold_at <= before):
                continue
            start = bought if bought > before else marks[instrument, bought, before]
            begin = cost if bought > before else worth(units, account, instrument, before)
            if sold_at and sold_at <= last:
                stop, end = sold_at, net
            else:
                stop = today if last == today else marks[instrument, bought, last]
                end = worth(units, account, instrument, last)
            if begin is None or end is None:
                missing.add(instrument)
                continue
            own[instrument] += end - begin
            index[instrument] += begin * (fund[stop] / fund[start] - 1)
        if last == today:
            for instrument, extra in change.items():
                own[instrument] += extra
        for (when, instrument), amount in paid.items():
            if when == year:
                own[instrument] += amount
        out.append(
            {
                "year": year,
                "own": sum(own.values(), ZERO),
                "index": sum(index.values(), ZERO),
                "rows": {pk: own[pk] - index[pk] for pk in own.keys() | index.keys() if pk not in missing},
                "missing": missing,
            }
        )
    return {"years": out, "reason": None}


def _add_months(day: date, months: int) -> date:
    from modules.intelligence.performance import _months_before

    return _months_before(day, -months)


def _purchases(user, today: date) -> tuple[list[dict], dict]:
    """Una fila por emisora y día con compras de fecha conocida, y las series de precio de cada emisora.

    Incluye las compras de los PDF que esperan a otro estado. `kind`: primera compra (no la tenías), o añadida por
    debajo o por encima de tu costo promedio de ese momento."""
    from modules.imports.pdf_backlog import missing_until
    from modules.intelligence.performance import _at, _series, growth
    from modules.technical.split_view import trade_split_ratio

    trades = []
    for account in InvestmentAccount.objects.filter(owner=user):
        txs = list(Transaction.objects.filter(account=account, status=CONFIRMED, currency="USD"))
        pending, _ = missing_until(account, "USD", txs, today)
        # Un estimado posterior junta esas mismas compras: con los dos se contarían dos veces.
        since = {}
        for t in pending:
            since[t.instrument_id] = min(t.executed_at, since.get(t.instrument_id, t.executed_at))
        trades += [
            t
            for t in txs
            if t.origin != Transaction.Origin.SNAPSHOT
            or t.instrument_id not in since
            or t.executed_at < since[t.instrument_id]
        ] + pending
    names, by_instrument, series, out = _tickers(), defaultdict(list), {}, []
    splits = _split_after(user)
    for t in trades:
        by_instrument[t.instrument_id].append(t)
    for pk, own in by_instrument.items():
        if names.get(pk) in FUNDS:
            continue
        rows = growth(_series(pk)[0])
        if rows and pk in splits and rows[-1][0] < splits[pk]:
            rows = []
        series[pk] = rows, [r[0] for r in rows]
        units = cost = ZERO
        found = {}
        for t in sorted(own, key=lambda t: (t.executed_at, t.id)):
            day = _day(t.executed_at)
            close = _at(*series[pk], day)
            ratio = (
                trade_split_ratio(t.price_per_unit, Decimal(str(close[1])))
                if close and t.price_per_unit
                else None
            )
            quantity = t.quantity * (ratio or 1)
            if t.operation != Transaction.Operation.BUY:
                kept = max(units - quantity, ZERO) / units if units > 0 else ZERO
                units, cost = units * kept, cost * kept
                if units < Decimal("0.000001"):
                    units = cost = ZERO
                continue
            amount = t.quantity * t.price_per_unit + t.fees
            if t.origin not in UNDATED:
                row = found.get(day)
                if row is None:
                    kind = "first" if not units else "below" if amount / quantity < cost / units else "above"
                    row = found[day] = {
                        "instrument": pk, "ticker": names.get(pk) or t.instrument.name, "date": day, "kind": kind,
                        "units": ZERO, "amount": ZERO, "known": True,
                    }  # fmt: skip
                row["units"] += quantity
                row["amount"] += amount
                row["known"] &= ratio is not None
            units, cost = units + quantity, cost + amount
        out += found.values()
    return out, series


def _side(rows: list[dict], months: int) -> dict:
    known = [(r["ahead"][months], r["amount"]) for r in rows if r["ahead"][months] is not None]
    beat = sum(a > 0 for a, _ in known)
    return {
        "count": len(known),
        "beat": beat,
        "beat_pct": f"{beat / len(known) * 100:.0f}" if known else None,
        "median_points": f"{median(a for a, _ in known) * 100:.2f}" if known else None,
        "difference": _q(sum((Decimal(str(a)) * amount for a, amount in known), ZERO)) if known else None,
    }


def decisions(user, today: date) -> dict:
    from modules.intelligence.performance import _at, _fund

    rows, series = _purchases(user, today)
    fund, ticker = _fund(today)
    if not rows or not fund:
        reason = "tu libro no tiene compras con fecha conocida" if fund else f"faltan cierres de {FUNDS[0]}"
        return {"reason": reason, "horizons": [], "rows": [], "unknown": []}
    fund_days, last = [r[0] for r in fund], fund[-1][0]
    unknown = set()
    for row in rows:
        row["ahead"], row["waiting"] = dict.fromkeys(MONTHS), dict.fromkeys(MONTHS, False)
        prices, days = series[row["instrument"]]
        # Se parte de lo pagado, así que el fondo parte del día de la compra; al final, del día del cierre de la acción.
        bought = _at(prices, days, row["date"])
        index = _at(fund, fund_days, row["date"])
        for months in MONTHS:
            target = _add_months(row["date"], months)
            if target > last:
                row["waiting"][months] = True
                continue
            after = _at(prices, days, target)
            index_after = after and _at(fund, fund_days, after[0])
            if not (row["known"] and bought and index and after and index_after):
                unknown.add(row["ticker"])
                continue
            paid = float(row["amount"] / row["units"])
            own = bought[1] / paid * after[2] / bought[2]
            # A la centésima, como se muestra: un empate no es ganarle al índice.
            row["ahead"][months] = round(own - index_after[2] / index[2], 4)
    return {
        "reason": None,
        "fund": ticker,
        "as_of": last,
        "count": len(rows),
        "horizons": [
            {"months": m, "waiting": sum(r["waiting"][m] for r in rows)}
            | _side(rows, m)
            | {"kinds": {k: _side([r for r in rows if r["kind"] == k], m) for k in KINDS}}
            for m in MONTHS
        ],
        "rows": [
            {
                "ticker": r["ticker"],
                "date": r["date"],
                "amount": _q(r["amount"]),
                "kind": r["kind"],
                "ahead": {m: None if a is None else f"{a * 100:.2f}" for m, a in r["ahead"].items()},
                "waiting": [m for m in MONTHS if r["waiting"][m]],
            }
            for r in sorted(rows, key=lambda r: (r["date"], r["ticker"]), reverse=True)
        ],
        "unknown": sorted(unknown),
    }


def versus_index(user) -> dict:
    today, names = _day(timezone.now()), _tickers()
    results = stock_results(user).get("USD")
    if not results:
        return {"available": False, "reason": "Tu libro no tiene compras en dólares."}
    totals, years = results["totals"], by_year(user, today)
    current = years["years"][-1] if years["years"] else None
    this_year = current["rows"] if current else {}
    history = value_history(user)
    documented = history.get("documented") or {}
    adjusted = documented.get("market_adjusted")
    why = (
        history.get("reason") or documented.get("reason") or (documented.get("benchmark") or {}).get("reason")
    )
    total, index = (None if totals[k] is None else Decimal(totals[k]) for k in ("compared", "index"))
    return {
        "available": True,
        "currency": "USD",
        "fund": results["fund"],
        # Tu ganancia al cierre del último día del fondo, no la de hoy.
        "totals": {"total": totals["compared"], "index": totals["index"], "versus": totals["versus"]},
        "years": [
            {"year": y["year"], "missing": sorted(names.get(pk, "") for pk in y["missing"])}
            | {
                k: None if y["missing"] else _q(v)
                for k, v in (("own", y["own"]), ("index", y["index"]), ("versus", y["own"] - y["index"]))
            }
            for y in years["years"]
        ],
        "years_reason": years["reason"],
        "rows": [
            {k: r[k] for k in ("ticker", "held", "estimated", "versus")} | {"year": _q(this_year.get(r["instrument"]))}
            for r in results["rows"]
        ],
        "decisions": decisions(user, today),
        "adjusted": adjusted,
        "adjusted_reason": None if adjusted else why,
        "blend": None
        if total is None or index is None
        else [
            {"index_share": s, "gain": _q(total + (index - total) * s / 100), "extra": _q((index - total) * s / 100 + ZERO)}
            for s in SHARES
        ],
        "reason": None,
    }  # fmt: skip


class VersusIndexView(APIView):
    def get(self, request):
        return Response(versus_index(request.user))
