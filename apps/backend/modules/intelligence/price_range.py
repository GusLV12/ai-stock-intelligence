"""Dónde está el precio de cada acción: su rango de cierres de 52 semanas y el precio en que recuperas tu costo.

Solo lee cierres guardados. El rango usa precios de cierre, no máximos dentro del día, en la base de hoy si hubo un
split. El precio de recuperación es el costo promedio más la comisión que pagarías al vender, con el porcentaje que tu
broker te ha cobrado en el año más reciente del libro; no incluye impuestos ni el tipo de cambio.
"""

from datetime import timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from rest_framework.response import Response
from rest_framework.views import APIView

from modules.instruments.known import UNGROUPED, asset_class_for, industry_of
from modules.portfolio.broker_costs import fee_rates
from modules.portfolio.dashboard import _q, build_dashboard, report_dashboard, ticker_ids
from modules.technical.api import _bulk_bars_for
from modules.technical.split_view import JUMP

NY = ZoneInfo("America/New_York")
YEAR = timedelta(days=364)  # 52 semanas
GAP = timedelta(days=7)  # un puente largo no deja el historial atrasado ni incompleto
MIN_CLOSES = 20
ZERO, PLACES = Decimal(0), Decimal("0.0001")


def combined(rows: list[dict]) -> dict | None:
    """El portafolio da una fila por cuenta; aquí se suman. Un dato que falte en una deja el total sin cifra."""
    if len(rows) < 2:
        return rows[0] if rows else None

    def total(key):
        values = [r[key] for r in rows]
        return None if any(v is None for v in values) else sum((Decimal(v) for v in values), ZERO)

    quantity, cost, value, pnl = (
        total(k) for k in ("quantity", "cost_basis", "market_value", "unrealized_pnl")
    )
    return {
        **rows[0],
        "quantity": format(quantity.normalize(), "f"),
        "average_cost": None if cost is None else _q(cost / quantity),
        "cost_basis": _q(cost),
        "market_value": _q(value),
        "unrealized_pnl": _q(pnl),
        "unrealized_pct": _q(pnl / cost * 100) if pnl is not None and cost else None,
        "weight_pct": _q(total("weight_pct")),
    }


def year_range(closes: list, price: Decimal, day) -> dict:
    """`closes`: [(día, cierre)] en orden. Devuelve el rango de las 52 semanas que terminan en `day`, o `reason`."""
    closes = [(d, c) for d, c in closes if day - YEAR <= d <= day and c > 0]
    if len(closes) < MIN_CLOSES:
        return {"reason": "faltan cierres guardados"}
    last_day, last = closes[-1]
    if day - last_day > GAP:
        return {"reason": "los cierres guardados están atrasados"}
    if max(price / last, last / price) >= JUMP:
        return {"reason": "el precio y el último cierre difieren demasiado; puede ser un split"}
    seen = [*closes, (day, price)]
    # Si el mismo precio se repite, cuenta el día más reciente.
    high_day, high = max(seen, key=lambda c: (c[1], c[0]))
    low_day, low = min(seen, key=lambda c: (c[1], -c[0].toordinal()))
    return {
        "reason": None,
        "high": high,
        "high_date": high_day,
        "low": low,
        "low_date": low_day,
        "from_high_pct": (price / high - 1) * 100,
        "from_low_pct": (price / low - 1) * 100,
        "place_pct": (price - low) / (high - low) * 100 if high > low else None,
        "since": closes[0][0],
        "complete": closes[0][0] <= day - YEAR + GAP,
    }


def break_even(average_cost: Decimal, price: Decimal, rate: Decimal) -> dict:
    """Precio al que la venta, ya sin comisión, devuelve lo que costó."""
    target = average_cost / (1 - rate)
    return {"break_even": target, "to_break_even_pct": (target / price - 1) * 100}


def locate(rows: list[dict], rates: dict) -> list[dict]:
    """`rows`: {ticker, currency, instrument_id, price, day, average_cost}; `average_cost` es None si no la tienes."""
    ids = {r["instrument_id"] for r in rows if r["instrument_id"] and r["price"] and r["day"]}
    first = min((r["day"] for r in rows if r["instrument_id"] in ids), default=None)
    bars = _bulk_bars_for(ids, 400, since=first - YEAR, closes_only=True) if ids else {}
    out = []
    for r in rows:
        price, cost = r["price"], r["average_cost"]
        base = {k: r[k] for k in ("ticker", "currency", "price")} | {"date": r["day"]}
        if not price or r["day"] is None:
            out.append(base | {"reason": "no hay un precio guardado"})
            continue
        found, provider = bars.get(r["instrument_id"], ([], None))
        closes = [(b["date"], Decimal(str(b["close"])).quantize(PLACES)) for b in found]
        base |= year_range(closes, price, r["day"]) | {"provider": provider}
        if cost is not None and cost > 0:
            year, rate = rates.get(r["currency"], (None, ZERO))
            base |= break_even(cost, price, rate)
            base |= {"average_cost": cost, "fee_pct": rate * 100, "fee_year": year}
        out.append(base)
    return out


def shown(row: dict) -> dict:
    return {k: _q(v) if isinstance(v, Decimal) else v for k, v in row.items()}


def held_row(row: dict, instrument_id) -> dict:
    """Una posición de Portafolio en la forma que pide `locate`."""
    observed, cost = row["price_observed_at"], row["average_cost"]
    return {
        "ticker": row["ticker"],
        "currency": row["currency"],
        "instrument_id": instrument_id,
        "price": None if row["market_price"] is None else Decimal(row["market_price"]),
        "day": observed and observed.astimezone(NY).date(),
        "average_cost": None if cost is None else Decimal(cost),
    }


def _sector(ticker: str) -> str | None:
    """El mismo giro que usa Inteligencia, también en los fondos; None si la app no la tiene agrupada."""
    group = industry_of(ticker, asset_class_for(ticker))
    return None if group == UNGROUPED else group


def price_ranges(user) -> list[dict]:
    """Las emisoras que tienes, con los mismos precios y costos que muestra Portafolio, y su sector (agrupación propia)."""
    positions = (report_dashboard(user) or build_dashboard(user))["positions"]
    groups = {}
    for p in positions:
        groups.setdefault((p["ticker"], p["currency"]), []).append(p)
    ids = ticker_ids()
    rows = []
    for (ticker, _), same in groups.items():
        found = ids.get(ticker.upper(), set())
        rows.append(held_row(combined(same), next(iter(found)) if len(found) == 1 else None))
    return [shown(r) | {"sector": _sector(r["ticker"])} for r in locate(rows, fee_rates(user))]


class PriceRangeView(APIView):
    def get(self, request):
        return Response({"rows": price_ranges(request.user)})
