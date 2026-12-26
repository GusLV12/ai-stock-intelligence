"""Impacto de una compra o venta hipotética en la cartera (plan 8.5 y Etapa 9). Función pura: no guarda nada."""

from collections import defaultdict
from dataclasses import replace
from decimal import Decimal

from modules.instruments.known import industry_of

from . import risk
from .exposure import analyze
from .holdings import Holding

ZERO = Decimal(0)


class TradeImpactError(Exception):
    pass


def apply_trade(holdings: list, target: Holding, side: str, amount: Decimal, funding: str) -> list:
    """Cartera después de la operación, en USD. `target`: la emisora con su precio (cantidad y valor no se usan)."""
    same = [h for h in holdings if h.asset_class != "CASH" and _same(h, target)]
    others = [h for h in holdings if not any(h is s for s in same)]
    if any(h.value_base is None for h in same):
        raise TradeImpactError(f"{target.ticker} no tiene un valor en USD: no se puede simular.")
    held = sum((h.value_base for h in same), ZERO)
    if side == "sell" and amount > held:
        raise TradeImpactError(f"Solo tienes {held:.2f} USD de {target.ticker}.")
    if funding == "cash":
        others = _move_cash(others, amount if side == "sell" else -amount)
    after = held + amount if side == "buy" else held - amount
    if after > 0:
        others.append(replace(target, quantity=after / target.price, value=after, value_base=after))
    return others


def _same(h: Holding, target: Holding) -> bool:
    if h.instrument_id is None or target.instrument_id is None:
        return h.ticker.upper() == target.ticker.upper()
    return h.instrument_id == target.instrument_id


def _move_cash(holdings: list, amount: Decimal) -> list:
    """Suma o resta efectivo en USD, empezando por el saldo mayor. No permite quedar en negativo."""
    cash = sorted(
        (h for h in holdings if h.asset_class == "CASH" and h.value_base), key=lambda h: -h.value_base
    )
    available = sum((h.value_base for h in cash), ZERO)
    if available + amount < 0:
        raise TradeImpactError(
            f"El efectivo reportado ({available:.2f} USD) no alcanza. Elige «Con una aportación nueva»."
        )
    out = [h for h in holdings if not any(h is c for c in cash)]
    total = available + amount
    if total > 0:
        base = cash[0] if cash else Holding(
            "CASH", "Efectivo", None, "CASH", "non_financial", "USD", "", "", ZERO, Decimal(1), ZERO, ZERO, None, None
        )  # fmt: skip
        out.append(
            replace(base, currency="USD", quantity=total, price=Decimal(1), value=total, value_base=total)
        )
    return out


def _volatility(series: dict, result: dict) -> tuple[float | None, float]:
    """Volatilidad anual de la cartera y qué parte de lo invertido tiene historial."""
    weights = defaultdict(float)
    for p in result["positions"]:
        if p["asset_class"] != "CASH":
            weights[p["ticker"]] += float(p["weight"])
    invested = sum(weights.values())
    covered = sum(w for t, w in weights.items() if t in series)
    portfolio = risk.analyze(series, dict(weights))["portfolio"] if covered else None
    return (
        None if portfolio is None else portfolio["annualized_volatility"],
        covered / invested if invested else 0.0,
    )


def _side(result: dict, ticker: str, target: Holding, series: dict) -> dict:
    by_class, by_sector = result["by_asset_class"], result["by_industry"]
    mine = [p for p in result["positions"] if p["ticker"] == ticker and p["asset_class"] != "CASH"]
    volatility, coverage = _volatility(series, result)
    return {
        "total_usd": result["total_value_usd"],
        "position_usd": sum((p["value"] for p in mine), ZERO),
        "position_weight": sum((p["weight"] for p in mine), ZERO),
        "class_weight": by_class.get(target.asset_class, {}).get("weight", ZERO),
        "sector_weight": by_sector.get(industry_of(target.ticker, target.asset_class), {}).get(
            "weight", ZERO
        ),
        "cash_weight": by_class.get("CASH", {}).get("weight", ZERO),
        "top5_weight": result["concentration"]["top5_weight"],
        "effective_positions": result["concentration"]["effective_positions"],
        "volatility": volatility,
        "history_coverage": coverage,
        "breaches": result["breaches"],
    }


def common_dates(series: dict) -> dict:
    """Las mismas fechas para todas: si no, el antes y el después se medirían en periodos distintos."""
    if not series:
        return {}
    days = set.intersection(*({d for d, _ in bars} for bars in series.values()))
    if len(days) <= risk.MIN_OVERLAP:
        return {}
    return {t: [(d, p) for d, p in bars if d in days] for t, bars in series.items()}


def crossed_limits(before: dict, after: dict) -> tuple[list[dict], list[dict]]:
    """Límites de la política que se empezarían a incumplir y los que dejarían de incumplirse."""
    old, new = before.get("breaches", []), after["breaches"]
    known = {(b["type"], b["subject"]) for b in old}
    now = {(b["type"], b["subject"]) for b in new}
    return (
        [b for b in new if (b["type"], b["subject"]) not in known],
        [b for b in old if (b["type"], b["subject"]) not in now],
    )


def simulate(
    holdings: list, target: Holding, side: str, amount: Decimal, funding: str, policy=None, series=None
) -> dict:
    before = analyze(holdings, policy)
    after = analyze(apply_trade(holdings, target, side, amount, funding), policy)
    if not after["evaluable"]:
        raise TradeImpactError("La cartera quedaría vacía: no hay nada que comparar.")
    series = common_dates(series or {})
    out = {
        "ticker": target.ticker,
        "side": side,
        "amount_usd": amount,
        "shares": amount / target.price,
        "price": target.price,
        "funding": funding,
        "asset_class": target.asset_class,
        "industry": industry_of(target.ticker, target.asset_class),
        "before": _side(before, target.ticker, target, series) if before["evaluable"] else None,
        "after": _side(after, target.ticker, target, series),
        "excluded": before["excluded"],
    }
    out["new_breaches"], out["solved_breaches"] = crossed_limits(before, after)
    return out
