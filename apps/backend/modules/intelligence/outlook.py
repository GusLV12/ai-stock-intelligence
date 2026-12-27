"""Rango posible de la cartera (plan 8.5, escenario probabilístico): remuestreo por bloques de su propio pasado.

* Serie: a la cartera de hoy (pesos actuales, efectivo sin cambio) se le aplican los cambios de precio que tuvieron todas
  sus emisoras el MISMO día. Así se conserva cómo se mueven juntas, sin suponer una distribución ni una correlación.
* Camino: bloques de 21 sesiones seguidas elegidos al azar, uno por mes. Un bloque conserva las rachas de días agitados.
* Rendimiento: NO se usa el del pasado, porque las emisoras de hoy se eligieron sabiendo cómo les fue. Se quita el promedio
  histórico y se pone el anual que supone el usuario; el pasado solo aporta el tamaño de los altibajos.
* Prueba: en cada mes del historial se arma el rango solo con lo anterior y se cuenta si lo que pasó quedó dentro.

Funciones puras en float (medidas analíticas, no contabilidad) y con semilla fija: la misma entrada da la misma salida."""

import math
import random
from datetime import date
from itertools import pairwise

YEAR = 252
BLOCK = 21  # sesiones por mes
MIN_DAYS = 252  # un año de cambios comunes
MIN_COVERED = 0.8  # parte de lo invertido que debe tener historial
PATHS = 5000
SEED = 20_260_101
BAND = (0.10, 0.90)  # rango central: 8 de cada 10
MARKS = (0.10, 0.25, 0.50, 0.75, 0.90)
TESTED = (1, 3)  # meses con los que se prueba el rango
MIN_TESTS = 10


def quantile(ordered: list[float], q: float) -> float:
    """Percentil con interpolación lineal sobre una lista ya ordenada."""
    at = q * (len(ordered) - 1)
    low = math.floor(at)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (at - low)


def portfolio_logs(series: dict[str, list[tuple[date, float]]], weights: dict[str, float]) -> dict:
    """Cambios diarios (logarítmicos) de la cartera de hoy. `weights` sobre el valor total; «CASH» no cambia.

    Solo cuentan los días con cierre de todas las emisoras con historial. Lo que no lo tiene se reparte en proporción
    entre las demás; si pasa del 20 % de lo invertido no hay serie."""
    risky = {t: w for t, w in weights.items() if t != "CASH" and w > 0}
    invested = sum(risky.values())
    closes = {t: {d: p for d, p in series.get(t, []) if p > 0} for t in risky}
    usable = {t: c for t, c in closes.items() if len(c) > MIN_DAYS}
    out = {"logs": [], "from": None, "to": None, "covered": 0.0, "without_history": sorted(set(risky) - set(usable)),
           "starts_late": None, "reason": None}  # fmt: skip
    if not invested:
        out["reason"] = "No hay inversiones con precio: el efectivo no tiene altibajos que medir."
        return out
    out["covered"] = sum(risky[t] for t in usable) / invested
    if out["covered"] < MIN_COVERED:
        out["reason"] = (
            f"Solo {out['covered']:.0%} de lo que tienes invertido cuenta con un año de cierres; hace falta {MIN_COVERED:.0%}."
        )
        return out
    days = sorted(set.intersection(*(set(c) for c in usable.values())))
    if len(days) <= MIN_DAYS:
        out["reason"] = (
            f"Tus emisoras solo comparten {max(len(days) - 1, 0)} días de cierres; hacen falta {MIN_DAYS}."
        )
        return out
    share = {t: risky[t] / out["covered"] for t in usable}
    for before, day in pairwise(days):
        change = sum(w * (usable[t][day] / usable[t][before] - 1) for t, w in share.items())
        out["logs"].append(math.log1p(change))
    out["from"], out["to"] = days[0], days[-1]
    latest = max(usable, key=lambda t: (min(usable[t]), t))
    if (min(usable[latest]) - min(min(c) for c in usable.values())).days > 7:
        out["starts_late"] = latest
    return out


def _shift(logs: list[float], annual: float) -> float:
    """Lo que se suma a cada día para que el promedio logarítmico sea el del rendimiento anual supuesto."""
    return math.log1p(annual) / YEAR - sum(logs) / len(logs)


def _blocks(logs: list[float], shift: float) -> list[tuple[float, float, float, float]]:
    """Por cada día inicial, 21 sesiones seguidas (al terminar la serie sigue por el principio, para que todos los días pesen
    igual): (cambio total, punto más alto, punto más bajo, mayor caída), en logaritmos desde el inicio del bloque."""
    out, n = [], len(logs)
    for start in range(n):
        level = high = low = fall = 0.0
        for i in range(BLOCK):
            level += logs[(start + i) % n] + shift
            high, low = max(high, level), min(low, level)
            fall = min(fall, level - high)
        out.append((level, high, low, fall))
    return out


def simulate(logs: list[float], months: int, annual: float, limit: float, paths: int = PATHS) -> dict:
    """Caminos de `months` meses. `annual`: rendimiento anual supuesto. `limit`: caída (0.20 = 20 %) cuya frecuencia se mide."""
    blocks, rng = _blocks(logs, _shift(logs, annual)), random.Random(SEED)
    by_month, falls = [[] for _ in range(months)], []
    for _ in range(paths):
        level = peak = fall = 0.0
        for ends in by_month:
            total, high, low, inner = blocks[rng.randrange(len(blocks))]
            fall = min(fall, inner, level + low - peak)
            peak = max(peak, level + high)
            level += total
            ends.append(level)
        falls.append(1 - math.exp(fall))
    falls.sort()
    path = []
    for ends in by_month:
        ends.sort()
        path.append([math.expm1(quantile(ends, q)) for q in MARKS])
    last = by_month[-1]
    return {
        "path": path,  # por mes, el cambio en cada percentil de MARKS
        "worst_5": math.expm1(quantile(last, 0.05)),
        "best_5": math.expm1(quantile(last, 0.95)),
        "loss_share": sum(v < 0 for v in last) / paths,
        "fall_share": sum(f >= limit for f in falls) / paths,
        "typical_fall": quantile(falls, 0.5),
        "paths": paths,
    }


def _band(logs: list[float], months: int, annual: float) -> tuple[float, float]:
    totals = [b[0] for b in _blocks(logs, _shift(logs, annual))]
    if months > 1:  # con un mes son todos los bloques posibles: no hace falta sortear
        rng = random.Random(SEED)
        totals = [sum(rng.choices(totals, k=months)) for _ in range(2000)]
    totals.sort()
    return quantile(totals, BAND[0]), quantile(totals, BAND[1])


def _as_rare(hits: int, n: int, p: float) -> float:
    """Probabilidad de un resultado tan raro como `hits` de `n` si cada uno acertara con probabilidad `p`."""
    odds = [math.comb(n, k) * p**k * (1 - p) ** (n - k) for k in range(n + 1)]
    return min(1.0, sum(o for o in odds if o <= odds[hits] * (1 + 1e-9)))


def backtest(logs: list[float], months: int, annual: float) -> dict:
    """Cuántas veces lo que pasó quedó dentro del rango armado solo con los días anteriores. Los periodos no se enciman."""
    length, inside, below, above = months * BLOCK, 0, 0, 0
    for start in range(MIN_DAYS, len(logs) - length + 1, length):
        low, high = _band(logs[:start], months, annual)
        actual = sum(logs[start : start + length])
        below += actual < low
        above += actual > high
        inside += low <= actual <= high
    tests = inside + below + above
    out = {"months": months, "tests": tests, "inside": inside, "below": below, "above": above, "fits": None}
    if tests >= MIN_TESTS:
        out["fits"] = _as_rare(inside, tests, BAND[1] - BAND[0]) >= 0.05
    return out


def goal_swings(
    logs: list[float], start: float, monthly: float, target: float, months: int, rates: dict
) -> dict:
    """La meta con altibajos: por cada rendimiento supuesto, el rango final y la parte de los caminos que la alcanza al llegar la
    fecha. Los tres rendimientos usan los mismos sorteos, para que solo cambie el supuesto."""
    paths = 2000 if months <= 120 else 1000
    base = [b[0] for b in _blocks(logs, -sum(logs) / len(logs))]
    out = {}
    for name, annual in rates.items():
        rng, step = random.Random(SEED), math.log1p(annual) / 12
        growth = [math.exp(total + step) for total in base]
        ends = []
        for _ in range(paths):
            value = start
            for factor in rng.choices(growth, k=months):
                value = value * factor + monthly
            ends.append(value)
        ends.sort()
        out[name] = {
            "low": quantile(ends, BAND[0]),
            "high": quantile(ends, BAND[1]),
            "reach_share": sum(v >= target for v in ends) / paths,
        }
    return {"paths": paths, "scenarios": out}
