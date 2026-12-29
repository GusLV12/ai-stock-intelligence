"""Tu rendimiento frente al índice con el mismo movimiento de mercado, y mezclas con una parte fija en el índice.

Usa los cambios diarios de «Evolución de tus acciones». La beta dice cuánto se movió tu cartera por cada 1 % del
índice; lo que queda al quitar beta × índice es lo que no explica el mercado. Son métricas analíticas en float: describen
el pasado y no predicen. No descuenta la tasa libre de riesgo: con beta mayor que 1 eso no te favorece.
"""

import math
from datetime import timedelta
from itertools import pairwise

TRADING_DAYS = 252
MIN_DAYS = 60
Z95 = 1.96
SHARES = (0, 30, 50, 100)  # % en el índice


def _chain(changes) -> float:
    level = 1.0
    for c in changes:
        level *= 1 + c
    return level - 1


def _worst_fall(changes) -> float:
    level = peak = 1.0
    worst = 0.0
    for c in changes:
        level *= 1 + c
        peak = max(peak, level)
        worst = min(worst, level / peak - 1)
    return worst


def _pct(value: float) -> str:
    return f"{value * 100:.2f}"


def _window(pairs: list) -> dict | None:
    """`pairs`: (día, cambio de tu cartera, cambio del índice)."""
    n = len(pairs)
    if n < MIN_DAYS:
        return None
    own, index = [p[1] for p in pairs], [p[2] for p in pairs]
    mean_own, mean_index = sum(own) / n, sum(index) / n
    variance = sum((m - mean_index) ** 2 for m in index)
    if variance == 0:
        return None
    beta = sum((r - mean_own) * (m - mean_index) for r, m in zip(own, index, strict=True)) / variance
    rest = [r - beta * m for r, m in zip(own, index, strict=True)]
    mean = sum(rest) / n
    # Dos grados de libertad: la media y la beta salen de los mismos días.
    error = math.sqrt(sum((e - mean) ** 2 for e in rest) / (n - 2) / n)
    low, high = ((mean + sign * Z95 * error) * TRADING_DAYS for sign in (-1, 1))
    same_risk = _chain(beta * m for m in index)
    return {
        "from": pairs[0][0],
        "to": pairs[-1][0],
        "days": n,
        "beta": f"{beta:.2f}",
        "own_pct": _pct(_chain(own)),
        "index_pct": _pct(_chain(index)),
        "same_risk_pct": _pct(same_risk),
        "extra_points": _pct(_chain(own) - same_risk),
        "annual_low_pct": _pct(low),
        "annual_high_pct": _pct(high),
        "clear": low > 0 or high < 0,
        "blend": [
            {
                "index_share": share,
                "twr_pct": _pct(_chain(mixed)),
                "worst_fall_pct": _pct(_worst_fall(mixed)),
            }
            for share in SHARES
            for mixed in [[r + (m - r) * share / 100 for r, m in zip(own, index, strict=True)]]
        ],
    }


def market_adjusted(steps: list[tuple], prices: list | None) -> dict | None:
    """`steps` y `prices` como en `monthly.month_by_month`. {all, year}: todo el periodo y sus últimos 365 días."""
    if not steps or not prices:
        return None
    pairs = [
        (day, float(growth) - 1, float(b / a) - 1)
        for (day, growth, _), (a, b) in zip(steps, pairwise(prices), strict=True)
        if growth is not None
    ]
    if not pairs:
        return None
    since = pairs[-1][0] - timedelta(days=365)
    return {"all": _window(pairs), "year": _window([p for p in pairs if p[0] > since])}
