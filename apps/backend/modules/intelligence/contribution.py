"""Cómo quedaría repartida una aportación nueva entre lo que ya tienes. Es aritmética: no elige emisoras ni registra nada.

Tres repartos, siempre comprando y sin tocar el efectivo que ya hay:
- `current`: en la proporción de hoy, así que los pesos no cambian.
- `equal`: la misma cantidad de dinero en cada emisora.
- `smallest`: primero las que menos valen, hasta emparejarlas entre sí o agotar la aportación.
"""

from dataclasses import replace
from decimal import ROUND_DOWN, Decimal

from .exposure import analyze
from .holdings import BASE_CURRENCY
from .trade_impact import crossed_limits

ZERO, HUNDRED = Decimal(0), Decimal(100)
MODES = ("current", "equal", "smallest")
DISCLAIMER = "Es un cálculo con los precios guardados, no una orden ni una recomendación de compra. Repartir así no evita pérdidas."


class ContributionError(ValueError):
    pass


def split(values: dict[str, Decimal], money: Decimal, mode: str) -> dict[str, Decimal]:
    """`values`: lo que vale hoy cada emisora. Devuelve cuánto dinero toca a cada una; suma `money`."""
    if mode == "current":
        total = sum(values.values(), ZERO)
        return {t: money * v / total for t, v in values.items()}
    if mode == "equal":
        return {t: money / len(values) for t in values}
    ordered = sorted(values.values())
    filled, level = ZERO, ZERO
    for n, value in enumerate(ordered, start=1):
        filled += value
        level = (filled + money) / n  # todas las primeras n quedarían en este valor
        if n == len(ordered) or level <= ordered[n]:
            break
    return {t: max(level - v, ZERO) for t, v in values.items()}


def spread(
    holdings: list,
    amount: Decimal,
    mode: str,
    fee_rate: Decimal = ZERO,
    only=None,
    policy: dict | None = None,
) -> dict:
    """`amount` en USD, comisiones incluidas. `only`: conjunto de símbolos; vacío es todo lo que tienes."""
    held = {}
    for h in holdings:
        if h.asset_class != "CASH":
            held.setdefault(h.ticker.upper(), []).append(h)
    ready = {
        t: rows
        for t, rows in held.items()
        if len({h.instrument_id for h in rows}) == 1
        and all(h.price and h.value_base and h.currency == BASE_CURRENCY for h in rows)
    }
    only = {t.upper() for t in only or ()}
    if unknown := sorted(only - set(held)):
        raise ContributionError(f"No tienes: {', '.join(unknown)}. Solo se reparte entre lo que ya tienes.")
    if blocked := sorted(only & (set(held) - set(ready))):
        raise ContributionError(f"Sin un precio en USD: {', '.join(blocked)}.")
    chosen = {
        t: sum((h.value_base for h in rows), ZERO) for t, rows in ready.items() if not only or t in only
    }
    if not chosen:
        raise ContributionError("No tienes posiciones con precio en USD entre las cuales repartir.")

    parts = split(chosen, amount / (1 + fee_rate), mode)
    rows, after, spent = [], list(holdings), ZERO
    before_total = sum((h.value_base for h in holdings if h.value_base is not None), ZERO)
    for ticker, money in parts.items():
        first = ready[ticker][0]
        shares = (money / first.price).quantize(Decimal(1).scaleb(-first.quantity_scale), rounding=ROUND_DOWN)
        if shares <= 0:
            continue
        cost = shares * first.price
        spent += cost
        after.append(replace(first, quantity=shares, value=cost, value_base=cost))
        rows.append({"ticker": ticker, "price": first.price, "shares": shares, "amount_usd": cost})
    if not rows:
        raise ContributionError("La aportación no alcanza para comprar ni la fracción mínima.")
    after_total = before_total + spent
    for row in rows:
        value = chosen[row["ticker"]]
        row["weight_before_pct"] = value / before_total * HUNDRED
        row["weight_after_pct"] = (value + row["amount_usd"]) / after_total * HUNDRED
    rows.sort(key=lambda r: (-r["amount_usd"], r["ticker"]))
    new, _ = crossed_limits(analyze(holdings, policy), analyze(after, policy))
    fees = spent * fee_rate
    return {
        "mode": mode,
        "amount_usd": amount,
        "rows": rows,
        "invested_usd": spent,
        "fees_usd": fees,
        "left_usd": amount - spent - fees,
        "untouched": len(chosen) - len(rows),
        "excluded": sorted(set(held) - set(ready)) if not only else [],
        "new_breaches": new,
        "has_policy": policy is not None,
        "disclaimer": DISCLAIMER,
    }
