"""Rendimiento de una emisora por periodo: solo precio, con dividendos reinvertidos y por año (plan 7.1 y 7.2).

Sale de los cierres guardados, sin descargar nada. El dividendo de cada día ex-dividendo se deduce del cierre ajustado,
como en `portfolio/dividends.py`, y se reinvierte ese mismo día, antes de impuestos y comisiones. No es el rendimiento
de tus compras: supone comprar al inicio del periodo y no mover nada."""

from bisect import bisect_right
from calendar import monthrange
from collections import defaultdict
from datetime import date

from modules.instruments.models import InstrumentIdentifier
from modules.portfolio.benchmark import FUNDS
from modules.portfolio.dividends import NOISE
from modules.pricing.history_models import DailyClose
from modules.technical.models import TechnicalClose
from modules.technical.split_view import split_factors

GAP = 7  # días: un puente largo no deja sin cierre de partida
SPARE = 22  # velas: un mes menos de historial no compensa terminar días antes
MONTHS = (("1 mes", 1), ("6 meses", 6), ("1 año", 12), ("3 años", 36), ("5 años", 60))
YEAR_DAYS = 365.25


def _months_before(day: date, months: int) -> date:
    index = day.year * 12 + day.month - 1 - months
    year, month = index // 12, index % 12 + 1
    return date(year, month, min(day.day, monthrange(year, month)[1]))


def _series(instrument_id) -> tuple[list, str | None]:
    """[(día, cierre, cierre ajustado)] de una sola tabla y proveedor: cada descarga ajusta su propia serie. Entre las
    que están al día gana la más larga, salvo que otra casi igual de larga tenga cierres más recientes."""
    found = defaultdict(list)
    for model in (DailyClose, TechnicalClose):
        for provider, *row in (
            model.objects.filter(instrument_id=instrument_id, adj_close__gt=0, close__gt=0)
            .order_by("date")
            .values_list("provider", "date", "close", "adj_close")
        ):
            found[model.__name__, provider].append((row[0], float(row[1]), float(row[2])))
    if not found:
        return [], None
    newest = max(rows[-1][0] for rows in found.values())
    recent = {k: rows for k, rows in found.items() if (newest - rows[-1][0]).days <= GAP}
    longest = max(len(rows) for rows in recent.values())
    near = {k: rows for k, rows in recent.items() if longest - len(rows) <= SPARE}
    key = max(near, key=lambda k: (near[k][-1][0], len(near[k])))
    return recent[key], key[1]


def growth(rows: list) -> list[tuple[date, float, float]]:
    """[(día, precio en la base de hoy, valor de un título con sus dividendos reinvertidos)]."""
    factors = split_factors([(close, adjusted) for _, close, adjusted in rows])
    out, held, before = [], 1.0, None
    for (day, close, adjusted), factor in zip(rows, factors, strict=True):
        price = close * factor
        ratio = adjusted / price
        if before is not None:
            paid = 1 - before / ratio
            # Una caída negativa es la frontera entre dos descargas: no es un pago.
            if paid > float(NOISE):
                held /= 1 - paid
        before = ratio
        out.append((day, price, price * held))
    return out


def _at(rows, days, day):
    i = bisect_right(days, day)
    return rows[i - 1] if i and (day - days[i - 1]).days <= GAP else None


def _change(rows, days, start, end):
    """(solo precio, con dividendos, días) entre dos fechas, o None si falta algún extremo."""
    a, b = _at(rows, days, start), _at(rows, days, end)
    if a is None or b is None or a[0] >= b[0]:
        return None
    return b[1] / a[1] - 1, b[2] / a[2] - 1, (b[0] - a[0]).days


def _pct(value):
    return None if value is None else f"{value * 100:.2f}"


def _fund(end: date):
    """El fondo del S&P 500 con más historial que llegue hasta `end`."""
    best, name = [], None
    ids = InstrumentIdentifier.objects.filter(kind="TICKER", value__in=FUNDS)
    for value, pk in sorted(ids.values_list("value", "instrument_id"), key=lambda r: FUNDS.index(r[0])):
        rows, _ = _series(pk)
        if rows and _at(rows, [r[0] for r in rows], end) and len(rows) > len(best):
            best, name = rows, value
    return growth(best), name


def performance(instrument, ticker: str) -> dict:
    raw, provider = _series(instrument.id)
    if len(raw) < 2:
        return {
            "reason": "Faltan cierres guardados. Ábrela en Técnico para descargar su historial.",
            "rows": [],
        }
    rows = growth(raw)
    days, end = [r[0] for r in rows], rows[-1][0]
    index, fund = ([], None) if ticker in FUNDS else _fund(end)
    index_days = [r[0] for r in index]
    periods = [(label, _months_before(end, months)) for label, months in MONTHS]
    periods.insert(2, ("Este año", date(end.year - 1, 12, 31)))
    out = []
    for label, start in periods:
        own = _change(rows, days, start, end)
        if own is None:
            continue
        price, total, span = own
        other = _change(index, index_days, start, end) if index else None
        out.append(
            {
                "label": label,
                "from": _at(rows, days, start)[0],
                "price_pct": _pct(price),
                "total_pct": _pct(total),
                # Por año solo si el periodo pasa de uno: anualizar unos meses exagera.
                "annual_pct": _pct((1 + total) ** (YEAR_DAYS / span) - 1) if span > 370 else None,
                "index_pct": _pct(other[1]) if other else None,
            }
        )
    return {
        "reason": None if out else "Hace falta al menos un mes de cierres guardados.",
        "rows": out,
        "as_of": end,
        "since": days[0],
        "provider": provider,
        "index": fund,
        "missing": [label for label, _ in periods if label not in {r["label"] for r in out}],
    }
