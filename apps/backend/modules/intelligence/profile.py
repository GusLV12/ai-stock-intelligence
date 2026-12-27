"""Perfil de la cartera (plan 8.3): país, tamaño de las empresas, valor, crecimiento e impulso.

Solo lee lo guardado. Describe lo que se tiene hoy; ninguna cifra dice si conviene comprar o vender.

* País: el de la sede principal (`instruments/known.py`), no de dónde vienen sus ventas.
* Tamaño: valor de mercado en USD, con las acciones del último ejercicio anual.
* P/E y P/S de la cartera: valor de las acciones entre la parte de utilidades o ventas que les toca. Las pérdidas restan;
  promediar los P/E de cada emisora las escondería.
* Crecimiento: ingresos del último ejercicio frente al anterior, ponderado por el valor de cada posición.
* Impulso: rendimiento con dividendos de hace 12 meses a hace 1 mes. Se deja fuera el último mes, como en la definición usual.
* Solidez: margen, ROIC, deuda y razón corriente de cada empresa en su último ejercicio (`fundamentals/quality.py`).
"""

from collections import defaultdict
from datetime import date
from decimal import Decimal

from rest_framework.response import Response
from rest_framework.views import APIView

from modules.fundamentals.multiples import for_instrument, fx_to, trailing_of
from modules.fundamentals.quality import measures, net_debt
from modules.fundamentals.services import latest_years
from modules.instruments.known import country_of
from modules.instruments.models import Instrument
from modules.valuations.fair_value import plain

from .holdings import load_holdings
from .performance import _change, _fund, _months_before, _series, growth

ZERO = Decimal(0)
COMPANIES = ("STOCK", "ADR")
MIN_COVERAGE = Decimal("0.75")  # con menos, el dato describiría a unas cuantas y no a la cartera
SIZES = (  # desde este valor de mercado, en USD
    (Decimal(200_000_000_000), "Muy grandes"),
    (Decimal(10_000_000_000), "Grandes"),
    (Decimal(2_000_000_000), "Medianas"),
    (ZERO, "Pequeñas"),
)
FUNDS, NO_DATA = "Fondos y metales", "Sin dato"
SOLID = ("operating_margin", "roic", "debt_years", "current_ratio")


def size_of(cap: Decimal | None) -> str:
    return NO_DATA if cap is None else next(name for floor, name in SIZES if cap >= floor)


def _bucket(asset_class: str, own: str) -> str:
    if asset_class in COMPANIES:
        return own
    return FUNDS if asset_class == "ETF" else asset_class


def _yields(instrument, m: dict, years: list) -> tuple[Decimal | None, Decimal | None]:
    """(utilidad, ventas) por cada unidad de valor de mercado. La utilidad puede ser negativa. No parte de los múltiplos
    mostrados, que van redondeados: con un P/S de 0.25 el error sería notable."""
    cap = (m.get("recent") or {}).get("market_cap")
    figures = (trailing_of(instrument, years) or years[0]) if cap else None
    fx = fx_to(figures.currency, m["currency"]) if cap and Decimal(cap) > 0 else None
    if fx is None:
        return None, None
    base = Decimal(cap) * fx[0]
    return tuple(None if v is None else v / base for v in (figures.net_income, figures.revenue))


def _income_growth(years: list) -> Decimal | None:
    if len(years) < 2:
        return None
    now, before = years[:2]
    if now.fiscal_year - before.fiscal_year != 1 or now.currency != before.currency:
        return None
    if now.revenue is None or not before.revenue or before.revenue <= 0:
        return None
    return now.revenue / before.revenue - 1


def _solidity(ins, years: list) -> dict:
    bank = ins.sector_kind == "bank"
    found = measures(years[0], years[1] if len(years) > 1 else None, bank) if years else {}
    owed = net_debt(years[0]) if years and not bank else None
    return {
        **{key: found.get(key) for key in SOLID},
        "bank": bank,
        # Debe, y lo que genera al operar no alcanza para medir en cuántos años lo pagaría.
        "debt_uncovered": owed is not None
        and owed > 0
        and years[0].ebitda is not None
        and years[0].ebitda <= 0,
    }


def _covered(rows, key) -> dict:
    """Filas con el dato y qué parte del valor en empresas representan."""
    total = sum((r["value"] for r in rows), ZERO)
    known = [r for r in rows if r[key] is not None]
    share = sum((r["value"] for r in known), ZERO) / total if total else ZERO
    return {
        "rows": known,
        "coverage": share,
        "missing": sorted(r["ticker"] for r in rows if r[key] is None),
        "enough": share >= MIN_COVERAGE,
    }


def _average(rows, key) -> dict:
    found = _covered(rows, key)
    out = {"value": None, "top": None, "coverage": found["coverage"], "missing": found["missing"]}
    if found["enough"]:
        base = sum(r["value"] for r in found["rows"])
        parts = {r["ticker"]: r["value"] * r[key] / base for r in found["rows"]}
        out["value"] = sum(parts.values(), ZERO)
        name = max(parts, key=lambda t: abs(parts[t]))  # una sola emisora puede mover todo el promedio
        out["top"] = {"ticker": name, "points": parts[name]}
    return out


def _multiple(rows, key) -> dict:
    found = _average(rows, key)
    share = found["value"]
    # Con pérdidas en conjunto no hay múltiplo que calcular.
    found["value"] = 1 / share if share is not None and share > 0 else None
    found["negative"] = share is not None and share <= 0
    return found


def _momentum(ids: set) -> tuple[dict, dict | None]:
    """({instrument_id: rendimiento}, periodo con el fondo del S&P 500). Todas, con las mismas fechas."""
    series = {pk: growth(_series(pk)[0]) for pk in ids}
    series = {pk: rows for pk, rows in series.items() if rows}
    if not series:
        return {}, None
    last = max(rows[-1][0] for rows in series.values())
    start, end = _months_before(last, 12), _months_before(last, 1)

    def between(rows):
        change = _change(rows, [r[0] for r in rows], start, end)
        return None if change is None else Decimal(repr(change[1]))

    index, fund = _fund(end)
    period = {"from": start, "to": end, "index": fund, "index_value": between(index) if index else None}
    return {pk: between(rows) for pk, rows in series.items()}, period


def _groups(rows, key, total) -> dict:
    out = defaultdict(lambda: {"value": ZERO, "tickers": set()})
    for r in rows:
        out[r[key]]["value"] += r["value"]
        out[r[key]]["tickers"].add(r["ticker"])
    return {
        name: {"value": g["value"], "weight": g["value"] / total, "tickers": sorted(g["tickers"])}
        for name, g in sorted(out.items(), key=lambda kv: (-kv[1]["value"], kv[0]))
    }


def profile(user) -> dict:
    loaded = load_holdings(user)
    held = {}
    for h in loaded["holdings"]:
        if h.value_base is None or h.value_base <= 0:
            continue
        row = held.setdefault(
            (h.ticker, h.instrument_id),
            {"ticker": h.ticker, "id": h.instrument_id, "asset_class": h.asset_class, "value": ZERO},
        )
        row["value"] += h.value_base
    excluded = sorted({h.ticker for h in loaded["holdings"] if h.value_base is None})
    base = {"excluded": excluded, "provenance": loaded["provenance"], "fx": loaded["fx"]}
    total = sum((r["value"] for r in held.values()), ZERO)
    if not total:
        return {
            **base,
            "evaluable": False,
            "note": "Sin posiciones valoradas: no hay cartera que describir.",
        }

    rows = sorted(held.values(), key=lambda r: (-r["value"], r["ticker"]))
    instruments = Instrument.objects.in_bulk([r["id"] for r in rows if r["id"] is not None])
    companies = [r for r in rows if r["asset_class"] in COMPANIES]
    moves, period = _momentum({r["id"] for r in companies if r["id"] is not None})
    sources, ended = set(), []
    for r in rows:
        r["weight"] = r["value"] / total
        cap = r["earnings"] = r["sales"] = r["growth"] = r["pe"] = None
        r |= {**dict.fromkeys(SOLID), "bank": False, "debt_uncovered": False}
        ins = instruments.get(r["id"])
        if r["asset_class"] in COMPANIES and ins:
            m, years = for_instrument(ins, r["ticker"]), latest_years(ins)
            # El tamaño se compara en USD: en otra moneda de precio no se clasifica.
            recent = m.get("recent") or {}
            cap = (
                Decimal(recent["market_cap"]) if recent.get("market_cap") and m["currency"] == "USD" else None
            )
            r["earnings"], r["sales"] = _yields(ins, m, years)
            r["pe"], r["growth"] = recent.get("pe"), _income_growth(years)
            r |= _solidity(ins, years)
            if m.get("source"):
                sources.add(m["source"])
                ended.append(recent["period_end"])
        r["market_cap"], r["momentum"] = cap, moves.get(r["id"])
        r["country"] = _bucket(r["asset_class"], country_of(r["ticker"]) or NO_DATA)
        r["size"] = _bucket(r["asset_class"], size_of(cap))

    return {
        **base,
        "evaluable": True,
        "as_of": date.today(),
        "total_value_usd": total,
        "companies_weight": sum((r["value"] for r in companies), ZERO) / total,
        "by_country": _groups(rows, "country", total),
        "by_size": _groups(rows, "size", total),
        "pe": _multiple(companies, "earnings"),
        "ps": _multiple(companies, "sales"),
        "growth": _average(companies, "growth"),
        "momentum": {**_average(companies, "momentum"), **(period or {})},
        "min_coverage": MIN_COVERAGE,
        "sources": sorted(sources),
        "oldest_period": min(ended) if ended else None,
        "rows": [
            {
                k: r[k]
                for k in (
                    "ticker",
                    "weight",
                    "country",
                    "size",
                    "market_cap",
                    "pe",
                    "growth",
                    "momentum",
                    *SOLID,
                    "bank",
                    "debt_uncovered",
                )
            }
            | {"loss": r["earnings"] is not None and r["earnings"] < 0}
            for r in companies
        ],
    }


class ProfileView(APIView):
    def get(self, request):
        return Response(plain(profile(request.user)))
