"""Métricas de riesgo HISTÓRICAS (plan 8.3): volatilidad, caída máxima y correlaciones con ventana explícita.

Son descriptivas del pasado reciente: no predicen. Se calculan sobre cierres diarios (sin dividendos reinvertidos).
Las series sin historial suficiente se marcan; nunca se rellenan ni se asumen. Aritmética en float: son métricas
analíticas, no asientos contables."""

import math
from datetime import date
from itertools import combinations, pairwise

TRADING_DAYS = 252
MIN_OBSERVATIONS = 30  # retornos por activo
MIN_OVERLAP = 60  # fechas comunes para correlacionar un par
TAIL = 0.05  # peor 5 % de los días
MIN_TAIL_DAYS = 100  # con menos, ese 5 % serían menos de cinco días


def returns(bars: list[tuple[date, float]]) -> list[tuple[date, float]]:
    """Retornos simples entre cierres consecutivos de la serie."""
    out = []
    for (_, p0), (d1, p1) in pairwise(bars):
        if p0 > 0:
            out.append((d1, p1 / p0 - 1))
    return out


def _mean(xs):
    return sum(xs) / len(xs)


def _stdev(xs):
    m = _mean(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))


def max_drawdown(bars: list[tuple[date, float]]) -> float:
    peak, worst = bars[0][1], 0.0
    for _, p in bars:
        peak = max(peak, p)
        worst = min(worst, p / peak - 1)
    return worst


def correlation(a: list[float], b: list[float]) -> float | None:
    if len(a) != len(b) or len(a) < 2:
        return None
    ma, mb = _mean(a), _mean(b)
    va = sum((x - ma) ** 2 for x in a)
    vb = sum((y - mb) ** 2 for y in b)
    if va == 0 or vb == 0:
        return None  # una serie sin variación no tiene correlación definida
    return sum((x - ma) * (y - mb) for x, y in zip(a, b, strict=True)) / math.sqrt(va * vb)


def beta(own: dict[date, float], index: dict[date, float]) -> float | None:
    """Cuánto se movió, en promedio, por cada 1 % del índice, en las fechas comunes."""
    common = sorted(set(own) & set(index))
    if len(common) < MIN_OVERLAP:
        return None
    x, y = [index[d] for d in common], [own[d] for d in common]
    mx, my = _mean(x), _mean(y)
    variance = sum((v - mx) ** 2 for v in x)
    if variance == 0:
        return None
    return sum((a - mx) * (b - my) for a, b in zip(x, y, strict=True)) / variance


def daily_losses(daily: dict[date, float]) -> dict | None:
    """Pérdida diaria con simulación histórica: los días tal como fueron, sin suponer una distribución.
    VaR: la pérdida menor del peor 5 % de los días. Expected Shortfall: el promedio de ese 5 %."""
    if len(daily) < MIN_TAIL_DAYS:
        return None
    ordered = sorted(daily.items(), key=lambda item: item[1])
    tail = ordered[: math.ceil(len(ordered) * TAIL)]
    return {
        "var_95": max(0.0, -tail[-1][1]),
        "expected_shortfall_95": max(0.0, -_mean([r for _, r in tail])),
        "tail_days": len(tail),
        "worst_day": {"date": ordered[0][0], "return": ordered[0][1]},
    }


def worst_fall(daily: dict[date, float], start: date) -> dict:
    """Mayor caída desde un máximo, encadenando los cambios diarios. `start`: día anterior al primer cambio."""
    level = peak = 1.0
    peak_date, out = start, {"value": 0.0, "peak_date": None, "trough_date": None, "recovered_date": None}
    out_peak = None
    for day, change in sorted(daily.items()):
        level *= 1 + change
        if out_peak is not None and out["recovered_date"] is None and level >= out_peak:
            out["recovered_date"] = day
        if level >= peak:
            peak, peak_date = level, day
        elif level / peak - 1 < out["value"]:
            out = {
                "value": level / peak - 1,
                "peak_date": peak_date,
                "trough_date": day,
                "recovered_date": None,
            }
            out_peak = peak
    return out


def risk_shares(rets, weights: dict[str, float], by_day: dict[date, float]) -> dict | None:
    """Parte de la varianza de la cartera que aporta cada emisora: w·cov(emisora, cartera)/var(cartera). Suman 1;
    una negativa la reduce."""
    days = sorted(by_day)
    mean = _mean([by_day[d] for d in days])
    variance = sum((by_day[d] - mean) ** 2 for d in days)
    if variance == 0:
        return None
    out = {}
    for t, w in weights.items():
        own = _mean([rets[t][d] for d in days])
        out[t] = w * sum((rets[t][d] - own) * (by_day[d] - mean) for d in days) / variance
    return dict(sorted(out.items(), key=lambda item: -item[1]))


def analyze(
    series: dict[str, list[tuple[date, float]]],
    weights: dict[str, float] | None = None,
    index: list[tuple[date, float]] | None = None,
) -> dict:
    """`series`: {ticker: [(fecha, cierre)] ordenado}. `weights`: pesos sobre el VALOR TOTAL (incluye efectivo, que
    aporta volatilidad cero). `index`: cierres del índice para la beta."""
    per_asset, rets, skipped = {}, {}, {}
    market = dict(returns(index)) if index else {}
    for t, bars in series.items():
        r = returns(bars)
        if len(r) < MIN_OBSERVATIONS:
            skipped[t] = f"Historial insuficiente ({len(r)} retornos; mínimo {MIN_OBSERVATIONS})."
            continue
        values = [x for _, x in r]
        rets[t] = dict(r)
        per_asset[t] = {
            "observations": len(r), "from": bars[0][0], "to": bars[-1][0],
            "annualized_volatility": _stdev(values) * math.sqrt(TRADING_DAYS),
            "max_drawdown": max_drawdown(bars),
            "return_over_window": bars[-1][1] / bars[0][1] - 1,
            "beta": beta(rets[t], market),
        }  # fmt: skip

    pairs, matrix = [], {t: {} for t in rets}
    for a, b in combinations(sorted(rets), 2):
        common = sorted(set(rets[a]) & set(rets[b]))
        if len(common) < MIN_OVERLAP:
            matrix[a][b] = matrix[b][a] = None
            continue
        c = correlation([rets[a][d] for d in common], [rets[b][d] for d in common])
        matrix[a][b] = matrix[b][a] = c
        if c is not None:
            pairs.append({"a": a, "b": b, "correlation": c, "overlap_days": len(common)})
    for t, row in matrix.items():
        row[t] = 1.0
    pairs.sort(key=lambda p: -p["correlation"])

    out = {
        "window": {
            "from": min((v["from"] for v in per_asset.values()), default=None),
            "to": max((v["to"] for v in per_asset.values()), default=None),
        },
        "assets": per_asset,
        "correlation_matrix": matrix,
        "most_correlated_pairs": pairs[:5],
        "average_pairwise_correlation": _mean([p["correlation"] for p in pairs]) if pairs else None,
        "skipped": skipped,
        "portfolio": None,
        "warnings": ["Métricas históricas del pasado reciente: no son una predicción de riesgo futuro."],
    }
    if weights:
        out["portfolio"] = _portfolio(rets, weights, out["warnings"], market, series)
    if skipped:
        out["warnings"].append("Emisoras sin historial suficiente: " + ", ".join(sorted(skipped)) + ".")
    return out


def _portfolio(rets, weights, warnings, market, series):
    """Volatilidad del portafolio con los pesos dados sobre las fechas comunes de todas las series con historial."""
    covered = {t: w for t, w in weights.items() if t in rets and w > 0}
    total_risky = sum(w for t, w in weights.items() if t != "CASH" and w > 0)
    covered_weight = sum(covered.values())
    if len(covered) < 1:
        return None
    common = sorted(set.intersection(*(set(rets[t]) for t in covered)))
    if len(common) < MIN_OVERLAP:
        warnings.append(
            f"Solo {len(common)} fechas comunes entre las posiciones: no se calculan las medidas del portafolio."
        )
        return None
    by_day = {d: sum(w * rets[t][d] for t, w in covered.items()) for d in common}  # el efectivo aporta 0
    daily = list(by_day.values())
    losses = daily_losses(by_day)
    if losses is None:
        warnings.append(
            f"Hay {len(common)} días comunes y hacen falta {MIN_TAIL_DAYS} para estimar la pérdida en un día malo."
        )
    # Cierre del que parte el primer cambio común: ahí empieza la caída si nunca hubo un máximo posterior.
    start = max(max(d for d, _ in series[t] if d < common[0]) for t in covered)
    cov_ratio = covered_weight / total_risky if total_risky else 0.0
    if cov_ratio < 0.8:
        warnings.append(
            f"Las posiciones con historial cubren {cov_ratio:.0%} del valor invertido: las medidas del portafolio son parciales."
        )
    # Con las mismas fechas que el portafolio: con ventanas distintas la comparación podía salir negativa.
    annual = math.sqrt(TRADING_DAYS)
    weighted_avg_vol = sum(w * _stdev([rets[t][d] for d in common]) * annual for t, w in covered.items())
    vol = _stdev(daily) * math.sqrt(TRADING_DAYS)
    return {
        "annualized_volatility": vol,
        "observations": len(common),
        "from": common[0],
        "to": common[-1],
        "beta": beta(by_day, market),
        "daily_losses": losses,
        "worst_fall": worst_fall(by_day, start),
        "risk_shares": risk_shares(rets, covered, by_day),
        "covered_weight": covered_weight,
        "covered_share_of_invested": cov_ratio,
        "weighted_average_asset_volatility": weighted_avg_vol,
        "diversification_benefit": weighted_avg_vol - vol,  # >= 0: la diversificación reduce la volatilidad
    }
