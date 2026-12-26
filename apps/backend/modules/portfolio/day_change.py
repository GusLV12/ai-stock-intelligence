"""Cuánto cambió cada posición en su última sesión: precio observado contra el cierre de la sesión anterior.

Se aplica a los títulos que se tienen hoy: una compra del mismo día cuenta como si ya se tuviera. No incluye
dividendos. Sin un cierre anterior comparable no hay cifra, y el total solo existe si todas las posiciones se miden
en la misma sesión y contra el mismo día.
"""

from collections import defaultdict
from datetime import timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from modules.pricing.history_models import DailyClose

NY = ZoneInfo("America/New_York")
MAX_GAP = 5  # días naturales entre dos sesiones seguidas: un puente de jueves a martes
WINDOW = 15  # días de cierres que se leen antes del precio más antiguo
ZERO, CENT = Decimal(0), Decimal("0.01")


def _recent_closes(first_days: dict) -> dict:
    """{emisora: [(día, cierre)]} en una sola base si hubo un split. Lee solo los últimos días de cada proveedor."""
    # Al importar el módulo habría un ciclo: Técnico usa las posiciones valoradas, que usan el dashboard.
    from modules.technical.api import _bars_of, _close_bar, _pick_provider
    from modules.technical.models import TechnicalClose

    rows, technical = defaultdict(lambda: defaultdict(dict)), defaultdict(set)
    since = min(first_days.values()) - timedelta(days=WINDOW)
    for model in (DailyClose, TechnicalClose):  # el mismo día manda el cierre de Técnico
        for r in model.objects.filter(instrument_id__in=list(first_days), date__gte=since).values_list(
            "instrument_id", "provider", "date", "close", "adj_close", named=True
        ):
            rows[r.instrument_id][r.provider][r.date] = r
            if model is TechnicalClose:
                technical[r.instrument_id].add(r.provider)
    out = {}
    for ident, by_provider in rows.items():
        provider = _pick_provider({p: sorted(d) for p, d in by_provider.items()}, technical[ident])
        out[ident] = [
            (b["date"], Decimal(str(b["close"]))) for b in _bars_of(by_provider[provider], _close_bar)
        ]
    return out


def _session(price: Decimal, day, from_report: bool, closes: list):
    """(sesión del precio, día del cierre anterior, ese cierre) o None si no se puede comparar."""
    from modules.technical.split_view import JUMP

    before = [c for c in closes if c[0] <= day]
    # Un reporte bajado en fin de semana, en asueto o antes de abrir trae todavía el último cierre.
    if before and before[-1][0] < day:
        same = from_report and before[-1][1].quantize(CENT) == price.quantize(CENT)
        if day.weekday() >= 5 or same:
            day = before[-1][0]
    earlier = [c for c in before if c[0] < day]
    if not earlier:
        return None
    base_day, base = earlier[-1]
    if (day - base_day).days > MAX_GAP or base <= 0 or price <= 0:
        return None
    if max(price / base, base / price) >= JUMP:
        return None  # puede ser un split que el historial aún no muestra
    return day, base_day, base


def day_changes(rows: list[dict]) -> tuple[list, dict]:
    """`rows`: {ticker, currency, instrument_id, quantity, price, observed_at, from_report}, una por posición.

    Devuelve ([(cambio, porcentaje) o None] en el mismo orden, {moneda: resumen})."""
    days = {
        i: r["observed_at"].astimezone(NY).date()
        for i, r in enumerate(rows)
        if r["price"] is not None and r["observed_at"] and r["instrument_id"] is not None
    }
    first_days = {}
    for i, day in days.items():
        ident = rows[i]["instrument_id"]
        first_days[ident] = min(day, first_days.get(ident, day))
    closes = _recent_closes(first_days) if first_days else {}
    found = {
        i: session
        for i, day in days.items()
        if (r := rows[i])
        and (session := _session(r["price"], day, r["from_report"], closes.get(r["instrument_id"], [])))
    }
    out, summary = [None] * len(rows), {}
    for currency in {r["currency"] for r in rows}:
        mine = [i for i, r in enumerate(rows) if r["currency"] == currency]
        sessions = [found[i][:2] for i in mine if i in found]
        if not sessions:
            summary[currency] = None
            continue
        common = max(sessions)
        change = before = ZERO
        missing = []
        for i in mine:
            if i not in found or found[i][:2] != common:
                missing.append(rows[i]["ticker"])
                continue
            base, quantity, price = found[i][2], rows[i]["quantity"], rows[i]["price"]
            out[i] = (quantity * (price - base), (price / base - 1) * 100)
            change += out[i][0]
            before += quantity * base
        summary[currency] = {
            "date": common[0],
            "against": common[1],
            "change": None if missing else change,
            "pct": None if missing or not before else change / before * 100,
            "missing": sorted(set(missing)),
        }
    return out, summary
