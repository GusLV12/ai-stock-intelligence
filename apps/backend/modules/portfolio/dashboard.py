"""Datos del dashboard. Cantidades y costos salen del libro; el valor es títulos × último precio
observado (con su proveedor y antigüedad). Sin precio, la posición queda "sin precio": nunca se
inventa un valor ni se mezcla en los totales de mercado."""

from collections import defaultdict
from decimal import Decimal

from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView

from modules.accounts.models import InvestmentAccount
from modules.imports.models import PositionSnapshot
from modules.imports.snapshots import snapshot_cash
from modules.instruments.models import InstrumentIdentifier
from modules.pricing.models import MarketPrice
from modules.pricing.services import FALLBACK_PROVIDERS, latest_fx
from modules.technical.split_view import JUMP, unexplained_jump

from .api import _positions_for
from .day_change import day_changes
from .ledger_price import LedgerPrices
from .models import CashEvent, Transaction
from .performance import money_weighted_return
from .report_lines import current_lines, ticker_ids

ZERO = Decimal(0)
CENT = Decimal("0.01")


def _q(v: Decimal | None, places=CENT):
    return None if v is None else str(v.quantize(places))


def _total_with_cash(market_value, cash, complete):
    """Posiciones más efectivo del reporte. Si falta un precio o un saldo no hay total: nunca uno parcial."""
    return market_value + cash if complete and market_value is not None and cash is not None else None


def _day_total(summary):
    """Cambio de la última sesión para la respuesta; None si ninguna posición se puede comparar."""
    if summary is None:
        return None
    return {**summary, "change": _q(summary["change"]), "pct": _q(summary["pct"])}


def _day_fields(change):
    """(importe, porcentaje) de una posición, ya con formato."""
    return {"day_change": _q(change and change[0]), "day_change_pct": _q(change and change[1])}


def _age_hours(now, moment):
    return round((now - moment).total_seconds() / 3600, 1)


def cash_flows(accounts, tickers=None) -> dict:
    """Depósitos, retiros, dividendos y retenciones confirmados del libro, por moneda. Son los movimientos
    registrados en su periodo, no un saldo: no sustituyen ni se suman al efectivo del reporte GBM."""
    if tickers is None:
        tickers = dict(
            InstrumentIdentifier.objects.filter(kind="TICKER").values_list("instrument_id", "value")
        )
    out = {}
    events = CashEvent.objects.filter(account__in=accounts, status=Transaction.Status.CONFIRMED).order_by(
        "occurred_at", "id"
    )
    for ev in events:
        cur = out.setdefault(
            ev.currency,
            {
                "totals": defaultdict(lambda: ZERO),
                "issuers": defaultdict(lambda: ZERO),
                "from": ev.occurred_at,
            },
        )
        cur["to"] = ev.occurred_at
        cur["totals"][ev.kind] += ev.amount
        if ev.kind in (CashEvent.Kind.DIVIDEND, CashEvent.Kind.WITHHOLDING):
            cur["issuers"][tickers.get(ev.instrument_id, "Sin emisora")] += ev.signed_amount
    return {
        currency: {
            "from": c["from"],
            "to": c["to"],
            "deposits": _q(c["totals"]["DEPOSIT"]),
            "withdrawals": _q(c["totals"]["WITHDRAWAL"]),
            "dividends": _q(c["totals"]["DIVIDEND"]),
            "withholdings": _q(c["totals"]["WITHHOLDING"]),
            "net_dividends": _q(c["totals"]["DIVIDEND"] - c["totals"]["WITHHOLDING"]),
            "by_issuer": [
                {"ticker": ticker, "net": _q(net)}
                for ticker, net in sorted(c["issuers"].items(), key=lambda item: (-item[1], item[0]))
            ],
        }
        for currency, c in out.items()
    }


def build_dashboard(user, account_ids=None) -> dict:
    """account_ids (opcional) limita el resultado a esas cuentas (p. ej. las que autoriza una credencial MCP)."""
    now = timezone.now()
    tickers = {i.instrument_id: i.value for i in InstrumentIdentifier.objects.filter(kind="TICKER")}

    rows, observed, quotes = [], [], LedgerPrices(user)
    for r in _positions_for(user, account_ids=account_ids):
        closed = r["quantity"] == 0  # solo aporta resultado realizado: no necesita precio ni es una posición
        quote = None if closed else quotes.of(_instrument(r["instrument"]), r["account"])
        mp = quote and quote.observed
        cost = r["cost_basis"]
        price = quote and quote.price  # en la base de los títulos del libro
        value = ZERO if closed else (r["quantity"] * price) if price is not None else None
        if mp:
            observed.append(mp)
        rows.append(
            {
                "ticker": tickers.get(r["instrument"], r["instrument_name"]),
                "currency": r["currency"],
                "quantity": r["quantity"],
                "average_cost": r["average_cost"],
                "cost_basis": cost,
                "market_price": price,
                "market_value": value,
                "price_provider": mp.provider if mp else None,
                "price_observed_at": mp.observed_at if mp else None,
                "price_age_hours": _age_hours(now, mp.observed_at) if mp else None,
                "unrealized_pnl": None if value is None else value - cost,
                "unrealized_pct": None if value is None or cost == 0 else (value - cost) / cost * 100,
                "realized_pnl": r["realized_pnl"],
                "instrument_id": r["instrument"],
                "factor": quote.factor if quote else 1,
            }
        )
    held = [row for row in rows if row["quantity"] > 0]
    changes, day = day_changes(
        [
            {
                **{k: row[k] for k in ("ticker", "currency", "instrument_id")},
                # Contra los cierres se compara el precio observado, con los títulos en esa misma base.
                "quantity": row["quantity"] * row["factor"],
                "price": row["market_price"] and row["market_price"] / row["factor"],
                "observed_at": row["price_observed_at"],
                "from_report": row["price_provider"] == "GBM_REPORT",
            }
            for row in held
        ]
    )
    for row, change in zip(held, changes, strict=True):
        row["day"] = change

    totals = defaultdict(lambda: defaultdict(lambda: ZERO))
    for row in rows:
        t = totals[row["currency"]]
        t["cost_basis"] += row["cost_basis"]
        t["realized_pnl"] += row["realized_pnl"]
        if row["market_value"] is not None and row["quantity"] > 0:
            t["market_value"] += row["market_value"]
            t["priced_cost_basis"] += row["cost_basis"]
            t["priced_count"] += 1

    cash = defaultdict(lambda: ZERO)
    cash_dates = defaultdict(list)
    latest_snap = {}
    snap_qs = PositionSnapshot.objects.filter(account__owner=user)
    if account_ids is not None:
        snap_qs = snap_qs.filter(account_id__in=list(account_ids))
    for s in snap_qs.order_by("as_of"):
        latest_snap[s.account_id] = s
    cash_by_account = {account_id: snapshot_cash(s) for account_id, s in latest_snap.items()}
    for s in latest_snap.values():
        amount, conflict = cash_by_account[s.account_id]
        if amount is not None and not conflict:
            cash[s.cash_currency] += amount
            cash_dates[s.cash_currency].append(s.as_of)

    acc_qs = InvestmentAccount.objects.filter(owner=user)
    if account_ids is not None:
        acc_qs = acc_qs.filter(id__in=list(account_ids))
    accounts = list(acc_qs)
    out_totals = {}
    for cur, t in totals.items():
        mv, pc = t["market_value"], t["priced_cost_basis"]
        # La moneda base no limita las monedas que puede tener una cuenta. Sin un
        # reporte de cada cuenta no se puede afirmar que el efectivo esté completo.
        cash_accounts = accounts
        cash_complete = bool(cash_accounts) and all(
            a.id in latest_snap
            and cash_by_account[a.id][0] is not None
            and latest_snap[a.id].cash_currency == cur
            for a in cash_accounts
        )
        priced_all = all(r["market_value"] is not None for r in rows if r["currency"] == cur)
        out_totals[cur] = {
            "cost_basis": _q(t["cost_basis"]),
            "market_value": _q(mv) if t["priced_count"] else None,
            "total_value": _q(
                _total_with_cash(
                    mv if t["priced_count"] else None, cash.get(cur), cash_complete and priced_all
                )
            ),
            "unrealized_pnl": _q(mv - pc) if t["priced_count"] else None,
            "unrealized_pct": _q((mv - pc) / pc * 100) if pc else None,
            "realized_pnl": _q(t["realized_pnl"]),
            "cash": _q(cash[cur]) if cur in cash else None,
            "cash_observed_at": min(cash_dates[cur]) if cash_dates[cur] else None,
            "cash_complete": cash_complete,
            "day": _day_total(day.get(cur)),
            "cash_note": "Efectivo de los reportes disponibles; no refleja movimientos posteriores.",
        }

    fx_block = None
    if "USD" in out_totals and (fx := latest_fx("USD", "MXN")):
        total_usd = out_totals["USD"]["total_value"]
        fx_block = {
            "pair": "USD/MXN",
            "rate": str(fx.rate.normalize()),
            "provider": fx.provider,
            "observed_at": fx.observed_at,
            "age_hours": _age_hours(now, fx.observed_at),
            "total_value_mxn": _q(Decimal(total_usd) * fx.rate) if total_usd is not None else None,
            "is_fallback": fx.provider in FALLBACK_PROVIDERS,
            "note": "Tipo de cambio de referencia; no es el que aplica el broker.",
        }

    perf_account_ids = [a.id for a in accounts]
    newest = max((p.observed_at for p in observed), default=None)
    performance = {}
    for cur in out_totals:
        in_cur = [r for r in rows if r["currency"] == cur]
        priced_all = all(r["market_value"] is not None for r in in_cur)
        terminal = totals[cur]["market_value"] if priced_all else None
        performance[cur] = money_weighted_return(perf_account_ids, cur, terminal, newest or now, priced_all)

    # Nunca sumar cantidades expresadas en monedas diferentes para ponderar.
    total_mv = {cur: t["market_value"] for cur, t in totals.items()}
    positions = []
    for row in sorted(rows, key=lambda x: x["market_value"] or ZERO, reverse=True):
        if row["quantity"] == 0:
            continue
        mv = row["market_value"]
        positions.append(
            {
                "ticker": row["ticker"],
                "currency": row["currency"],
                "quantity": format(row["quantity"].normalize(), "f"),
                "average_cost": _q(row["average_cost"]),
                "cost_basis": _q(row["cost_basis"]),
                "market_price": _q(row["market_price"]),
                "market_value": _q(mv),
                "price_provider": row["price_provider"],
                "price_observed_at": row["price_observed_at"],
                "price_age_hours": row["price_age_hours"],
                "unrealized_pnl": _q(row["unrealized_pnl"]),
                "unrealized_pct": _q(row["unrealized_pct"]),
                "weight_pct": _q(mv / total_mv[row["currency"]] * 100)
                if mv is not None and total_mv[row["currency"]]
                else None,
                "realized_pnl": _q(row["realized_pnl"]),
                **_day_fields(row["day"]),
            }
        )

    prices = {
        "providers": sorted({p.provider for p in observed}),
        "uses_fallback": any(p.provider in FALLBACK_PROVIDERS for p in observed),
        "newest_at": max((p.observed_at for p in observed), default=None),
        "oldest_at": min((p.observed_at for p in observed), default=None),
        "oldest_age_hours": _age_hours(now, min(p.observed_at for p in observed)) if observed else None,
        "note": "Precios de reportes u observaciones registradas; no son tiempo real.",
    }
    has_opening = Transaction.objects.filter(
        account__in=accounts, origin="OPENING", status="CONFIRMED"
    ).exists()
    opening_note = "Costos de apertura aproximados (promedio de GBM a centavos). " if has_opening else ""
    return {
        "prices": prices,
        "fx": fx_block,
        "performance": performance,
        "totals_by_currency": out_totals,
        "cash_flows": cash_flows(accounts, tickers),
        "positions": positions,
        "unpriced_positions": sum(1 for r in rows if r["market_value"] is None),
        "disclaimer": (
            f"Resultados contables en moneda original. {opening_note}"
            "No es ganancia fiscal ni asesoría de inversión."
        ),
    }


def _instrument(pk):
    from modules.instruments.models import Instrument

    return Instrument.objects.get(pk=pk)


def _newer_prices(lines, as_of) -> dict:
    """{ticker: MarketPrice} observados después del reporte. Un símbolo que apunte a dos emisoras no se usa, ni
    un precio que se aleje más del doble o a la mitad del reportado, o que difiera mucho sin que los cierres guardados
    lo expliquen (posible split o símbolo equivocado). `lines` viene de `current_lines`."""
    found = ticker_ids()
    out = {}
    for line in lines:
        ids = found.get(line.ticker.upper(), set())
        if len(ids) != 1:
            continue
        mp = (
            MarketPrice.objects.filter(instrument_id=next(iter(ids)), observed_at__gt=as_of)
            .exclude(provider="GBM_REPORT")
            .first()
        )
        if mp is None or mp.price <= 0:
            continue
        if line.split_day and timezone.localtime(mp.observed_at).date() < line.split_day:
            continue  # precio anterior al split: está en la base vieja
        if line.market_price:
            change = mp.price / line.market_price
            if not Decimal("0.5") <= change <= 2:
                continue
            if max(change, 1 / change) >= JUMP and unexplained_jump(
                mp.instrument_id, mp.price, "MarketPrice"
            ):
                continue
        out[line.ticker] = mp
    return out


def report_dashboard(user, account_ids=None):
    """Vista de una fotografía GBM, sin modificar ni completar el libro contable."""
    query = InvestmentAccount.objects.filter(owner=user, broker=InvestmentAccount.Broker.GBM_USA)
    if account_ids is not None:
        query = query.filter(id__in=account_ids)
    accounts = list(query)
    if len(accounts) != 1:
        return None
    snapshots = PositionSnapshot.objects.filter(account=accounts[0]).order_by("-as_of", "-id")
    snapshot = snapshots.first()
    if snapshot is None:
        return None
    # En caso de fechas iguales no se puede afirmar qué reporte es posterior.
    if snapshots.filter(as_of=snapshot.as_of).count() != 1:
        return None
    previous = snapshots.filter(as_of__lt=snapshot.as_of).first()
    lines = list(snapshot.lines.all())
    before = {line.ticker: line.quantity for line in previous.lines.all()} if previous else {}
    after = {line.ticker: line.quantity for line in lines}
    changes = []
    if previous:
        for ticker in sorted(before.keys() | after.keys()):
            old, new = before.get(ticker, ZERO), after.get(ticker, ZERO)
            if old != new:
                changes.append(
                    {
                        "ticker": ticker,
                        "previous": str(old),
                        "current": str(new),
                        "kind": "ausente" if new == 0 else "disminucion" if new < old else "aumento",
                    }
                )

    active = current_lines([line for line in lines if line.quantity > 0], snapshot.as_of)
    newer = _newer_prices(active, snapshot.as_of)

    def price_of(line):
        return newer[line.ticker].price if line.ticker in newer else line.market_price

    def observed_of(line):
        return newer[line.ticker].observed_at if line.ticker in newer else snapshot.as_of

    costs_complete = all(line.average_cost is not None for line in active)
    prices_complete = all(price_of(line) is not None for line in active)

    def report_value(line):
        if line.ticker in newer:
            return line.quantity * newer[line.ticker].price
        if line.market_value is not None:
            return line.market_value
        return line.quantity * line.market_price if line.market_price is not None else None

    total_value = sum((report_value(line) for line in active if report_value(line) is not None), ZERO)
    total_cost = sum(
        (line.quantity * line.average_cost for line in active if line.average_cost is not None), ZERO
    )
    ids = ticker_ids()
    by_line, day = day_changes(
        [
            {
                "ticker": line.ticker,
                "currency": snapshot.cash_currency,
                "instrument_id": next(iter(found))
                if len(found := ids.get(line.ticker.upper(), set())) == 1
                else None,
                "quantity": line.quantity,
                "price": price_of(line),
                "observed_at": observed_of(line),
                "from_report": line.ticker not in newer,
            }
            for line in active
        ]
    )
    rows = []
    for line, change in zip(active, by_line, strict=True):
        value = report_value(line)
        cost = line.quantity * line.average_cost if line.average_cost is not None else None
        profit = value - cost if value is not None and cost is not None else None
        rows.append(
            {
                "ticker": line.ticker,
                "currency": snapshot.cash_currency,
                "quantity": format(line.quantity.normalize(), "f"),
                "split_ratio": None
                if line.split_ratio is None
                else format(line.split_ratio.normalize(), "f"),
                "average_cost": _q(line.average_cost),
                "cost_basis": _q(cost),
                "market_price": _q(price_of(line)),
                "market_value": _q(value),
                "price_provider": None
                if price_of(line) is None
                else newer[line.ticker].provider
                if line.ticker in newer
                else "GBM_REPORT",
                "price_observed_at": observed_of(line) if price_of(line) is not None else None,
                "price_age_hours": _age_hours(timezone.now(), observed_of(line))
                if price_of(line) is not None
                else None,
                "unrealized_pnl": _q(profit),
                "unrealized_pct": _q(profit / cost * 100) if profit is not None and cost else None,
                "weight_pct": _q(value / total_value * 100)
                if value is not None and total_value and prices_complete
                else None,
                "realized_pnl": None,
                **_day_fields(change),
            }
        )
    rows.sort(key=lambda row: Decimal(row["market_value"] or "0"), reverse=True)
    cur = snapshot.cash_currency
    reported_cash, cash_conflict = snapshot_cash(snapshot)
    pnl = total_value - total_cost if costs_complete and prices_complete else None
    totals = {
        cur: {
            "cost_basis": _q(total_cost) if costs_complete else None,
            "market_value": _q(total_value) if prices_complete else None,
            "total_value": _q(_total_with_cash(total_value, reported_cash, prices_complete)),
            "unrealized_pnl": _q(pnl),
            "unrealized_pct": _q(pnl / total_cost * 100) if pnl is not None and total_cost else None,
            "realized_pnl": None,
            "cash": _q(reported_cash),
            "cash_observed_at": snapshot.as_of if reported_cash is not None else None,
            "cash_complete": reported_cash is not None,
            "day": _day_total(day.get(cur)),
        }
    }
    fx = None
    if cur == "USD" and (rate := latest_fx("USD", "MXN")):
        total_usd = _total_with_cash(total_value, reported_cash, prices_complete)
        total_mxn = total_usd * rate.rate if total_usd is not None else None
        fx = {
            "pair": "USD/MXN",
            "rate": str(rate.rate.normalize()),
            "provider": rate.provider,
            "observed_at": rate.observed_at,
            "is_fallback": rate.provider in FALLBACK_PROVIDERS,
            "total_value_mxn": _q(total_mxn),
        }
    priced = [row for row in rows if row["price_provider"]]
    moments = [row["price_observed_at"] for row in priced]
    providers = sorted({row["price_provider"] for row in priced})
    return {
        "prices": {
            "providers": providers,
            "uses_fallback": any(p in FALLBACK_PROVIDERS for p in providers),
            "newest_at": max(moments, default=None),
            "oldest_at": min(moments, default=None),
            "oldest_age_hours": _age_hours(timezone.now(), min(moments)) if moments else None,
            "updated": len(newer),
        },
        "fx": fx,
        "performance": {
            cur: {
                "xirr_pct": None,
                "reason": "No evaluable con una fotografía de posiciones: faltan los movimientos conciliados.",
            }
        },
        "totals_by_currency": totals,
        "positions": rows,
        "unpriced_positions": sum(price_of(line) is None for line in active),
        "report": {
            "as_of": snapshot.as_of,
            "cash_conflict": cash_conflict,
            "omitted": snapshot.omitted,
            "previous_as_of": previous.as_of if previous else None,
            "changes": changes,
        },
        "disclaimer": "Posiciones y costos aproximados del reporte GBM; no incluyen movimientos posteriores. Los precios son del reporte o posteriores, según indica cada cifra. Las variaciones no prueban ventas ni resultados realizados.",
    }


class HistoryView(APIView):
    def get(self, request):
        from .history import value_history

        return Response(value_history(request.user))

    def post(self, request):
        """Trae de Banxico el FIX y el INPC que falten para medir en pesos. Solo se envían fechas."""
        from .api import fetch_banxico
        from .history import value_history
        from .pesos import missing_range

        block = value_history(request.user).get("documented", {}).get("mxn")
        reason = fetch_banxico(*missing_range(block)) if block else None
        return Response({**value_history(request.user), "fetch_reason": reason})


class DashboardView(APIView):
    def get(self, request):
        if request.query_params.get("source") == "report":
            data = report_dashboard(request.user)
            if data is not None:
                # Dividendos y depósitos salen del libro también en esta vista: no dependen de la fotografía.
                accounts = InvestmentAccount.objects.filter(owner=request.user)
                return Response({**data, "cash_flows": cash_flows(accounts)})
        return Response(build_dashboard(request.user))
