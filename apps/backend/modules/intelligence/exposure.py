"""Exposición y concentración del portafolio (plan 8.3). Función pura sobre las posiciones valoradas."""

from collections import defaultdict
from datetime import date
from decimal import Decimal

from modules.instruments.known import METALS, PEER_GROUPS, UNGROUPED, industry_of

from .look_through import look_through

ZERO = Decimal(0)
ONE = Decimal(1)
HUNDRED = Decimal(100)

OBJECTIVES = ("growth", "dividends", "mixed")


def _weights(rows, key):
    total = sum((r.value_base for r in rows), ZERO)
    acc = defaultdict(lambda: ZERO)
    for r in rows:
        acc[key(r)] += r.value_base
    # Con total 0 (p. ej. todo liquidado, solo efectivo) los pesos son 0, no una división indefinida.
    return {
        k: {"value": v, "weight": v / total if total else ZERO}
        for k, v in sorted(acc.items(), key=lambda kv: -kv[1])
    }


def _by_industry(holdings) -> dict:
    """Peso de cada sector sobre el valor total, con efectivo, para compararlo directo con el límite de la política."""
    out = _weights(holdings, lambda h: industry_of(h.ticker, h.asset_class))
    for name, group in out.items():
        group["tickers"] = sorted(
            {h.ticker for h in holdings if industry_of(h.ticker, h.asset_class) == name}
        )
    return out


def analyze(holdings: list, policy: dict | None = None, compositions: dict | None = None) -> dict:
    """`holdings`: objetos Holding. `compositions`: {instrument_id: FundComposition}. Solo cuentan los valorados y convertibles a USD; el resto se informa."""
    valued = [h for h in holdings if h.value_base is not None]
    excluded = [h.ticker for h in holdings if h.value_base is None]
    total = sum((h.value_base for h in valued), ZERO)
    if total <= 0:
        return {"total_value_usd": ZERO, "evaluable": False, "excluded": excluded,
                "note": "Sin posiciones valoradas: no hay exposición que calcular."}  # fmt: skip

    groups = {}
    ticker_ids = defaultdict(set)
    for h in valued:
        key = (h.ticker, h.instrument_id)
        if key not in groups:
            groups[key] = {
                "ticker": h.ticker,
                "instrument_id": h.instrument_id,
                "asset_class": h.asset_class,
                "value": ZERO,
            }
        groups[key]["value"] += h.value_base
        if h.instrument_id is not None:
            ticker_ids[h.ticker].add(h.instrument_id)
    pos_weights = []
    for p in sorted(groups.values(), key=lambda item: -item["value"]):
        p["weight"] = p["value"] / total
        p["display_name"] = (
            f"{p['ticker']} (instrumento {p['instrument_id']})"
            if len(ticker_ids[p["ticker"]]) > 1
            else p["ticker"]
        )
        pos_weights.append(p)
    ws = [p["weight"] for p in pos_weights]
    hhi = sum((w * w for w in ws), ZERO)
    risky = [p for p in pos_weights if p["asset_class"] != "CASH"]
    out = {
        "evaluable": True,
        "total_value_usd": total,
        "positions": pos_weights,
        "by_asset_class": _weights(valued, lambda h: h.asset_class),
        "by_sector_kind": _weights([h for h in valued if h.asset_class != "CASH"], lambda h: h.sector_kind),
        "by_industry": _by_industry(valued),
        "by_currency": _weights(valued, lambda h: h.currency),
        "by_broker": _weights(valued, lambda h: h.broker),
        "concentration": {
            "hhi": hhi,
            "effective_positions": ONE / hhi,
            "largest": {"ticker": pos_weights[0]["ticker"], "weight": ws[0]},
            "top3_weight": sum(ws[:3], ZERO),
            "top5_weight": sum(ws[:5], ZERO),
            "position_count": len(risky),
        },
        "etf_look_through": look_through(pos_weights, compositions or {}, date.today()),
        "excluded": excluded,
        "reconciliation": {"sum_of_weights": sum(ws, ZERO), "total_value_usd": total},
        "breaches": [],
    }
    if excluded:
        out["warnings"] = [f"Sin precio o sin conversión a USD, fuera de los pesos: {', '.join(excluded)}."]
    if metals := out["etf_look_through"]["metal_funds"]:
        text = "es un fondo" if len(metals) == 1 else "son fondos"
        verb = "contiene" if len(metals) == 1 else "contienen"
        out.setdefault("warnings", []).append(
            f"{' y '.join(metals)} {text} de metales: no {verb} empresas, así que no hay composición que cargar."
        )
    if ungrouped := out["by_industry"].get(UNGROUPED):
        out.setdefault("warnings", []).append(
            f"La app no tiene un sector asignado para {', '.join(ungrouped['tickers'])}: no cuenta en el máximo por sector."
        )
    if policy:
        out["breaches"] = check_policy(pos_weights, out["by_asset_class"], policy, out["by_industry"])
        out["policy"] = {k: policy.get(k) for k in ("name", "objective", "max_position_pct", "max_class_pct")}
    return out


def check_policy(pos_weights, by_class, policy: dict, by_industry: dict) -> list[dict]:
    """Límites de la política (porcentajes 0–100). Solo se reportan incumplimientos; no se ordena nada."""
    breaches = []
    max_pos = policy.get("max_position_pct")
    if max_pos is not None:
        for p in pos_weights:
            if p["asset_class"] != "CASH" and p["weight"] * HUNDRED > max_pos:
                breaches.append({"type": "position", "subject": p["ticker"], "weight_pct": p["weight"] * HUNDRED,
                                 "limit_pct": max_pos, "excess_pct": p["weight"] * HUNDRED - max_pos})  # fmt: skip
    for cls, limit in (policy.get("max_class_pct") or {}).items():
        w = by_class.get(cls, {}).get("weight", ZERO) * HUNDRED
        if w > limit:
            breaches.append(
                {
                    "type": "asset_class",
                    "subject": cls,
                    "weight_pct": w,
                    "limit_pct": limit,
                    "excess_pct": w - limit,
                }
            )
    max_industry = policy.get("max_industry_pct")
    if max_industry is not None:
        for name, group in by_industry.items():
            w = group["weight"] * HUNDRED
            if (name in PEER_GROUPS or name == METALS) and w > max_industry:
                breaches.append({"type": "industry", "subject": name, "weight_pct": w,
                                 "limit_pct": max_industry, "excess_pct": w - max_industry})  # fmt: skip
    min_cash = policy.get("min_cash_pct")
    if min_cash is not None:
        cash = by_class.get("CASH", {}).get("weight", ZERO) * HUNDRED
        if cash < min_cash:
            breaches.append(
                {
                    "type": "min_cash",
                    "subject": "CASH",
                    "weight_pct": cash,
                    "limit_pct": min_cash,
                    "excess_pct": min_cash - cash,
                }
            )
    return breaches
