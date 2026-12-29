"""Evolución del valor de las acciones y rendimiento del periodo documentado.

El valor diario sale del libro (títulos de cada día por su cierre) y solo llega hasta la última operación o
movimiento de efectivo real: después el libro tiene movimientos estimados, con los que no se puede reconstruir
ningún día. Para lo posterior quedan los totales que reportó GBM. No incluye efectivo.

Las operaciones de ese periodo ya leídas de los PDF que esperan a sustituir un estimado posterior también cuentan, sin
escribirse en el libro: sin ellas faltarían títulos que sí se tenían. Si alguna no se puede contar, se avisa.
"""

from bisect import bisect_right
from collections import defaultdict
from datetime import datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from modules.accounts.models import InvestmentAccount
from modules.imports.models import PositionSnapshot
from modules.imports.pdf_backlog import missing_until
from modules.instruments.models import InstrumentIdentifier
from modules.technical.api import _bulk_bars_for
from modules.technical.split_view import trade_split_ratio

from .benchmark import compare
from .market_adjusted import market_adjusted
from .models import CashEvent, StockSplit, Transaction
from .monthly import month_by_month
from .performance import MIN_DAYS, xirr
from .pesos import in_pesos

MX = ZoneInfo("America/Mexico_City")
ZERO = Decimal(0)
ESTIMATED = ("SNAPSHOT",)
QTY_TOLERANCE = Decimal("0.000001")
MAX_BARS = 2000
CLOSE_GAP = 7  # días que puede tener el último cierre para valorar un día


def _day(moment):
    return moment.astimezone(MX).date()


def _q(value):
    return f"{value:.2f}"


def _report_points(account) -> list[dict]:
    points = {}
    for snapshot in PositionSnapshot.objects.filter(account=account).order_by("as_of", "id"):
        values = [line.market_value for line in snapshot.lines.all() if line.quantity > 0]
        if values and all(v is not None for v in values):
            points[_day(snapshot.as_of)] = sum(values, ZERO)  # del mismo día manda el último
    return [{"date": day.isoformat(), "value": _q(value)} for day, value in sorted(points.items())]


def _tickers(instrument_ids) -> str:
    names = InstrumentIdentifier.objects.filter(kind="TICKER", instrument_id__in=instrument_ids)
    return ", ".join(sorted(n.value for n in names))


def _trade_ratios(txs, closes, registered) -> tuple[dict, set]:
    """({operación: por cuánto multiplicar sus títulos}, emisoras cuya diferencia no se explica).

    Un split posterior a la venta total no está en el libro, pero sí en los cierres descargados después. Solo se
    comparan operaciones reales con el cierre de su mismo día; las que tienen split registrado ya se ajustan."""
    ratios, unclear = {}, set()
    for t in txs:
        if t.instrument_id in registered or t.origin in ("OPENING", *ESTIMATED) or t.price_per_unit <= 0:
            continue
        dates, prices = closes.get(t.instrument_id, ([], []))
        i = bisect_right(dates, _day(t.executed_at))
        if not i or dates[i - 1] != _day(t.executed_at):
            continue
        ratio = trade_split_ratio(t.price_per_unit, prices[i - 1])
        if ratio is None:
            unclear.add(t.instrument_id)
        elif ratio != 1:
            ratios[t.id] = ratio
    return ratios, unclear


def _documented(account, currency: str) -> dict:
    confirmed = Transaction.Status.CONFIRMED
    txs = list(
        Transaction.objects.filter(account=account, currency=currency, status=confirmed).order_by(
            "executed_at", "id"
        )
    )
    cash = list(CashEvent.objects.filter(account=account, currency=currency, status=confirmed))
    real = [_day(t.executed_at) for t in txs if t.origin not in ("SNAPSHOT", "OPENING")]
    real += [_day(e.occurred_at) for e in cash]
    if not txs or not real:
        return {"reason": "El libro no tiene operaciones documentadas."}
    end = max(real)
    if any(t.origin in ESTIMATED and _day(t.executed_at) <= end for t in txs):
        return {"reason": "Hay movimientos estimados dentro del periodo."}
    from_pdf, not_counted = missing_until(account, currency, txs, end)
    txs = sorted(txs + from_pdf, key=lambda t: t.executed_at)
    # Antes de un saldo de apertura el libro no está completo: el periodo empieza ahí, y las compras anteriores con
    # fecha real ya cuentan como títulos que se tenían.
    openings = [_day(t.executed_at) for t in txs if t.origin == "OPENING"]
    start = max(openings, default=_day(txs[0].executed_at))
    if start > end:
        return {"reason": "No hay operaciones documentadas después del saldo de apertura."}

    # Desde unos días antes de la primera operación: un día sin cierre usa el último anterior.
    since = min(start, _day(txs[0].executed_at)) - timedelta(days=CLOSE_GAP + 1)
    bars = _bulk_bars_for({t.instrument_id for t in txs}, MAX_BARS, since=since, closes_only=True)
    closes = {
        ident: ([b["date"] for b in rows], [Decimal(str(b["close"])) for b in rows])
        for ident, (rows, _) in bars.items()
    }
    splits = list(StockSplit.objects.filter(account=account, status=confirmed))
    if any(_day(s.effective_at) > start for s in splits) or any(
        "split_factor" in b and b["date"] >= start for rows, _ in bars.values() for b in rows
    ):
        # Los cierres ya guardados no se reescriben tras un split: la serie mezclaría dos bases de precio.
        return {"reason": "No evaluable: hubo un split y los cierres guardados pueden no estar ajustados."}
    ratios, unclear = _trade_ratios(txs, closes, {s.instrument_id for s in splits})
    if unclear:
        return {
            "reason": f"No evaluable: el precio de tus operaciones de {_tickers(unclear)} no concuerda con sus "
            "cierres; puede haber un split que no se reconoce."
        }
    days = sorted({start, end} | {d for dates, _ in closes.values() for d in dates if start < d <= end})

    changes = []  # (día, emisora, títulos que suma o resta), en las unidades de hoy y en orden
    for t in txs:
        when, factor = _day(t.executed_at), ratios.get(t.id, Decimal(1))
        for s in splits:
            if s.instrument_id == t.instrument_id and _day(s.effective_at) > when:
                factor *= s.ratio
        sign = 1 if t.operation == Transaction.Operation.BUY else -1
        changes.append((when, t.instrument_id, sign * t.quantity * factor))

    values, missing = {}, set()
    held, done = defaultdict(lambda: ZERO), 0  # títulos al cierre del día que se valora
    for day in days:
        while done < len(changes) and changes[done][0] <= day:
            held[changes[done][1]] += changes[done][2]
            done += 1
        total = ZERO
        for ident, quantity in held.items():
            if quantity <= QTY_TOLERANCE:
                continue
            dates, prices = closes.get(ident, ([], []))
            i = bisect_right(dates, day)
            if not i or (day - dates[i - 1]).days > CLOSE_GAP:
                missing.add(ident)
                continue
            total += quantity * prices[i - 1]
        values[day] = total
    if missing:
        return {
            "reason": f"Faltan cierres de {_tickers(missing)}: descarga su historial para calcular la evolución."
        }

    # Compras, ventas y dividendos de cada día; lo de un día sin cierre cuenta en el siguiente.
    buys, sells, income = (defaultdict(lambda: ZERO) for _ in range(3))

    def bucket(when):
        return days[min(bisect_right(days, when) - (when in values), len(days) - 1)]

    for t in txs:
        when = _day(t.executed_at)
        if when <= start or when > end:
            continue
        gross = t.quantity * t.price_per_unit
        if t.operation == Transaction.Operation.BUY:
            buys[bucket(when)] += gross + t.fees
        else:
            sells[bucket(when)] += gross - t.fees
    for e in cash:
        when = _day(e.occurred_at)
        if start < when <= end and e.kind in (CashEvent.Kind.DIVIDEND, CashEvent.Kind.WITHHOLDING):
            income[bucket(when)] += e.signed_amount

    growth, invested, points, previous = Decimal(1), values[start], [], None
    steps = []  # (día, factor de crecimiento, resultado) para el detalle por mes
    flows = [(start, -values[start])]
    for day in days:
        if previous is not None:
            base, after = values[previous] + buys[day], values[day] + sells[day] + income[day]
            factor = after / base if base > 0 else None
            if factor is not None:
                growth *= factor
            steps.append((day, factor, after - base))
            invested += buys[day] - sells[day]
            net = sells[day] + income[day] - buys[day]
            if net:
                flows.append((day, net))
        points.append({"date": day.isoformat(), "value": _q(values[day]), "invested": _q(invested)})
        previous = day
    flows.append((end, values[end]))

    span = (end - start).days

    def money_return(dated):
        """Un periodo menor a un año no se presenta anualizado (criterio GIPS)."""
        rate = xirr([(_midnight(d), amount) for d, amount in dated]) if span >= MIN_DAYS else None
        return None if rate is None else f"{((1 + rate) ** (min(span, 365) / 365) - 1) * 100:.2f}"

    money = money_return([(day, float(amount)) for day, amount in flows])
    gain = (
        values[end] + sum(sells.values(), ZERO) + sum(income.values(), ZERO)
        - values[start] - sum(buys.values(), ZERO)
    )  # fmt: skip
    net_by_day = {start: values[start], **{d: buys[d] - sells[d] - income[d] for d in days[1:]}}
    benchmark = compare(days, net_by_day, values, CLOSE_GAP)
    index_prices = benchmark.pop("prices", None)
    monthly = month_by_month(steps, index_prices)
    if not benchmark["reason"]:
        benchmark["difference"] = gain - benchmark["gain"]
        benchmark["money_pct"] = money_return(benchmark.pop("flows"))
        benchmark |= {k: _q(benchmark[k]) for k in ("end_value", "gain", "twr_pct", "difference")}
    return {
        "from": start,
        "to": end,
        "points": points,
        "start_value": _q(values[start]),
        "end_value": _q(values[end]),
        "bought": _q(sum(buys.values(), ZERO)),
        "sold": _q(sum(sells.values(), ZERO)),
        "income": _q(sum(income.values(), ZERO)),
        "gain": _q(gain),
        "twr_pct": _q((growth - 1) * 100),
        "money_pct": money,
        "split_adjusted": _tickers({t.instrument_id for t in txs if t.id in ratios}),
        "from_pdf": {"count": len(from_pdf), "tickers": _tickers({t.instrument_id for t in from_pdf})}
        if from_pdf
        else None,
        "not_counted": {
            "count": len(not_counted),
            "tickers": ", ".join(sorted({e["ticker"] for e in not_counted})),
        }
        if not_counted
        else None,
        "annualized": money is not None and span >= 365,
        "benchmark": benchmark,
        "monthly": monthly,
        "market_adjusted": market_adjusted(steps, index_prices),
        "mxn": in_pesos(flows, gain, money_return) if currency == "USD" else None,
        "reason": None,
    }  # fmt: skip


def _midnight(day):
    return datetime(day.year, day.month, day.day, tzinfo=MX)


def value_history(user, currency: str = "USD") -> dict:
    accounts = list(InvestmentAccount.objects.filter(owner=user, broker=InvestmentAccount.Broker.GBM_USA))
    if len(accounts) != 1:
        return {"available": False, "reason": "Disponible con una sola cuenta de GBM Trading USA."}
    return {
        "available": True,
        "currency": currency,
        "documented": _documented(accounts[0], currency),
        "reports": _report_points(accounts[0]),
    }
