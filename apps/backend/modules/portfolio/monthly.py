"""Cómo te fue cada mes y cada año: resultado en dinero y rendimiento sin el efecto de tus aportaciones (TWR).

Parte de los mismos días que la evolución: los resultados de los meses suman el del periodo y sus rendimientos,
encadenados, dan el mismo TWR. El primer y el último mes solo cuentan los días que cubre el periodo.
"""

from decimal import Decimal
from itertools import groupby, pairwise

ZERO, ONE = Decimal(0), Decimal(1)


def _chain(factors) -> Decimal | None:
    """Rendimientos encadenados; None si en ningún momento hubo acciones (o cierres del índice)."""
    known, out = [f for f in factors if f is not None], ONE
    for f in known:
        out *= f
    return out if known else None


def _pct(factor) -> str | None:
    return None if factor is None else f"{(factor - 1) * 100:.2f}"


def _public(row: dict) -> dict:
    return {"gain": f"{row['gain']:.2f}", "twr_pct": _pct(row["growth"]), "index_pct": _pct(row["index"])}


def month_by_month(steps: list[tuple], prices: list | None) -> dict | None:
    """`steps`: (día, factor de crecimiento o None si no había acciones, resultado) desde el segundo día.
    `prices`: cierre ajustado del índice en cada día, con uno más al principio por el día inicial."""
    if not steps:
        return None
    index = [b / a for a, b in pairwise(prices)] if prices else [None] * len(steps)
    rows = [(day, growth, gain, i) for (day, growth, gain), i in zip(steps, index, strict=True)]

    def total(part):
        return {
            "gain": sum((r[2] for r in part), ZERO),
            "growth": _chain(r[1] for r in part),
            "index": _chain(r[3] for r in part),
        }

    months = [
        {"month": f"{key[0]}-{key[1]:02}"} | total(list(part))
        for key, part in groupby(rows, lambda r: (r[0].year, r[0].month))
    ]
    years = []
    for year, part in groupby(rows, lambda r: r[0].year):
        inside = [m for m in months if m["month"].startswith(f"{year}-")]
        years.append(
            {"year": year}
            | _public(total(list(part)))
            | {"months": [{"month": m["month"]} | _public(m) for m in inside]}
        )
    held = [m for m in months if m["growth"] is not None]
    compared = [m for m in held if m["index"] is not None]
    ranked = sorted(held, key=lambda m: m["growth"])
    return {
        "years": years,
        "count": len(held),
        # Con las cifras que se muestran: un empate a la centésima no es ganarle al índice.
        "positive": sum(Decimal(_pct(m["growth"])) > 0 for m in held),
        "compared": len(compared),
        "beat_index": sum(Decimal(_pct(m["growth"])) > Decimal(_pct(m["index"])) for m in compared),
        "best": {"month": ranked[-1]["month"]} | _public(ranked[-1]) if ranked else None,
        "worst": {"month": ranked[0]["month"]} | _public(ranked[0]) if ranked else None,
    }
