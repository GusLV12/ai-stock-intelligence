"""Posiciones valoradas del usuario como base común de exposición, rebalanceo y shocks.

Para cuentas GBM con fotografía disponible se usan posiciones y precios del último reporte; para las demás,
el libro y el último precio observado. El efectivo solo se incorpora si fue reportado."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from django.utils import timezone

from modules.accounts.models import InvestmentAccount
from modules.imports.models import PositionSnapshot
from modules.imports.snapshots import snapshot_cash
from modules.instruments.models import Instrument, InstrumentIdentifier
from modules.portfolio.api import _positions_for
from modules.portfolio.dashboard import _newer_prices
from modules.portfolio.ledger_price import LedgerPrices
from modules.portfolio.report_lines import current_lines
from modules.pricing.services import latest_fx

ZERO = Decimal(0)
BASE_CURRENCY = "USD"


@dataclass
class Holding:
    ticker: str
    name: str
    instrument_id: int | None
    asset_class: str
    sector_kind: str
    currency: str
    account: str
    broker: str
    quantity: Decimal
    price: Decimal | None
    value: Decimal | None  # en la moneda original
    value_base: Decimal | None  # en USD (None si no se pudo convertir o no hay precio)
    price_provider: str | None
    price_age_hours: float | None
    quantity_scale: int = 6
    position_source: str = "LIBRO"
    position_as_of: datetime | None = None


def _to_base(value: Decimal, currency: str, fx_usd_mxn: Decimal | None) -> Decimal | None:
    if currency == BASE_CURRENCY:
        return value
    if currency == "MXN" and fx_usd_mxn:
        return value / fx_usd_mxn
    return None


def load_holdings(user, account_ids=None) -> dict:
    """`account_ids` (opcional) limita todo a esas cuentas (p. ej. las que autoriza una credencial MCP)."""
    if account_ids is not None:
        account_ids = set(account_ids)
    now = timezone.now()
    fx = latest_fx("USD", "MXN")
    fx_rate = fx.rate if fx else None
    tickers = {i.instrument_id: i.value for i in InstrumentIdentifier.objects.filter(kind="TICKER")}
    instruments = {i.id: i for i in Instrument.objects.all()}
    accounts = {a.id: a for a in InvestmentAccount.objects.filter(owner=user)}

    selected_accounts = [a for a in accounts.values() if account_ids is None or a.id in account_ids]
    latest = {}
    snaps = PositionSnapshot.objects.filter(account_id__in=[a.id for a in selected_accounts])
    for snapshot in snaps.order_by("as_of", "id").prefetch_related("lines"):
        latest[snapshot.account_id] = snapshot
    reports = {
        a.id: latest[a.id]
        for a in selected_accounts
        if a.broker == InvestmentAccount.Broker.GBM_USA and a.id in latest and latest[a.id].lines.exists()
    }
    identifiers = defaultdict(set)
    for ident in InstrumentIdentifier.objects.filter(kind="TICKER"):
        identifiers[ident.value.upper()].add(ident.instrument_id)

    holdings, unpriced, unconverted, prices = [], [], [], LedgerPrices(user)
    for r in _positions_for(user, account_ids=account_ids):
        if r["account"] in reports:
            continue
        if r["quantity"] == 0:  # ya vendida: no es exposición ni "sin precio"
            continue
        ins = instruments[r["instrument"]]
        acc = accounts[r["account"]]
        quote = prices.of(ins, acc.id)
        mp, price = quote.observed, quote.price
        value = r["quantity"] * price if price is not None else None
        base = _to_base(value, r["currency"], fx_rate) if value is not None else None
        h = Holding(
            ticker=tickers.get(ins.id, ins.name), name=ins.name, instrument_id=ins.id, asset_class=ins.asset_class,
            sector_kind=ins.sector_kind, currency=r["currency"], account=acc.name, broker=acc.broker,
            quantity=r["quantity"], price=price, value=value, value_base=base,
            price_provider=mp.provider if mp else None,
            price_age_hours=round((now - mp.observed_at).total_seconds() / 3600, 1) if mp else None,
            quantity_scale=ins.quantity_scale,
        )  # fmt: skip
        holdings.append(h)
        if value is None:
            unpriced.append(h.ticker)
        elif base is None:
            unconverted.append(h.ticker)

    for account_id, snapshot in reports.items():
        account = accounts[account_id]
        lines = current_lines([ln for ln in snapshot.lines.all() if ln.quantity > 0], snapshot.as_of)
        newer = _newer_prices(lines, snapshot.as_of)  # el mismo precio que muestra el portafolio
        for line in lines:
            mp = newer.get(line.ticker)
            matches = identifiers.get(line.ticker.upper(), set())
            ins = instruments.get(next(iter(matches))) if len(matches) == 1 else None
            if ins and ins.currency != snapshot.cash_currency:
                ins = None
            price = mp.price if mp else line.market_price
            value = line.quantity * price if price is not None else None
            if mp is None and line.market_value is not None:
                value = line.market_value
            observed = mp.observed_at if mp else snapshot.as_of
            base = _to_base(value, snapshot.cash_currency, fx_rate) if value is not None else None
            h = Holding(
                ticker=line.ticker, name=ins.name if ins else line.ticker,
                instrument_id=ins.id if ins else None, asset_class=ins.asset_class if ins else "UNKNOWN",
                sector_kind=ins.sector_kind if ins else "unclassified", currency=snapshot.cash_currency,
                account=account.name, broker=account.broker, quantity=line.quantity, price=price,
                value=value, value_base=base,
                price_provider=None if price is None else mp.provider if mp else "GBM_REPORT",
                price_age_hours=round((now - observed).total_seconds() / 3600, 1) if price is not None else None,
                quantity_scale=ins.quantity_scale if ins else 8, position_source="GBM_REPORT",
                position_as_of=snapshot.as_of,
            )  # fmt: skip
            holdings.append(h)
            if value is None:
                unpriced.append(h.ticker)
            elif base is None:
                unconverted.append(h.ticker)

    # Efectivo del último reporte de cada cuenta (solo USD se incorpora a la base).
    cash = []
    for s in latest.values():
        amount, conflict = snapshot_cash(s)
        if amount is not None and amount > 0 and not conflict:
            base = _to_base(amount, s.cash_currency, fx_rate)
            h = Holding("CASH", f"Efectivo ({accounts[s.account_id].name})", None, "CASH", "non_financial", s.cash_currency,
                        accounts[s.account_id].name, accounts[s.account_id].broker, amount, Decimal(1),
                        amount, base, "REPORTE", None)  # fmt: skip
            cash.append(h)
    price_sources = [
        {"ticker": h.ticker, "account": h.account, "provider": h.price_provider, "age_hours": h.price_age_hours,
         "position_source": h.position_source, "position_as_of": h.position_as_of}
        for h in holdings
    ]  # fmt: skip
    cash_sources = [
        {
            "account": a.name,
            "source": latest[a.id].source,
            "observed_at": latest[a.id].as_of,
            "currency": latest[a.id].cash_currency,
            "available": snapshot_cash(latest[a.id])[0] is not None,
            "conflict": snapshot_cash(latest[a.id])[1],
        }
        if a.id in latest
        else {"account": a.name, "source": None, "observed_at": None, "currency": None, "available": False}
        for a in selected_accounts
    ]
    return {
        "holdings": [*holdings, *cash],
        "unpriced": unpriced,
        "unconverted": unconverted,
        "fx": {
            "pair": "USD/MXN",
            "rate": fx_rate,
            "provider": fx.provider,
            "observed_at": fx.observed_at,
            "age_hours": round((now - fx.observed_at).total_seconds() / 3600, 1),
        }
        if fx
        else None,
        "provenance": {"prices": price_sources, "cash_reports": cash_sources},
    }
