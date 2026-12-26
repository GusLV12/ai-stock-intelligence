"""Qué habría pasado con el mismo dinero en el S&P 500 (plan 7.6).

No se compara el rendimiento personal con el del índice sin más: cada aportación se repite el mismo día y por el mismo
importe en un fondo que sigue al índice, y cada retiro, en la misma proporción. El fondo se mide con su cierre ajustado, que reinvierte
sus dividendos antes de impuestos; los tuyos cuentan ya con la retención, así que la comparación favorece un poco
al fondo. Solo usa cierres guardados: no descarga nada.
"""

from bisect import bisect_right
from collections import defaultdict
from decimal import Decimal

from modules.instruments.models import InstrumentIdentifier
from modules.pricing.history_models import DailyClose
from modules.technical.models import TechnicalClose

FUNDS = ("VOO", "SPY", "IVV")  # siguen al S&P 500; se usa el primero que cubra el periodo
ZERO = Decimal(0)


def _index(ticker: str, days: list, gap: int):
    """(cierre ajustado del fondo en cada día, último día usado) de una sola serie, o None. Sin sesión, el cierre anterior."""
    ids = InstrumentIdentifier.objects.filter(kind="TICKER", value=ticker).values_list("instrument_id")
    series = defaultdict(list)  # no se mezclan proveedores ni tablas: cada descarga ajusta su propia serie
    for model in (TechnicalClose, DailyClose):
        for provider, day, adjusted in (
            model.objects.filter(instrument_id__in=ids, currency="USD", adj_close__gt=0, date__lte=days[-1])
            .order_by("date")
            .values_list("provider", "date", "adj_close")
        ):
            series[model, provider].append((day, adjusted))
    # La más reciente; entre las que llegan al mismo día, la más larga.
    for rows in sorted(series.values(), key=lambda rows: (rows[-1][0], len(rows)), reverse=True):
        dates, out = [d for d, _ in rows], []
        for day in days:
            i = bisect_right(dates, day)
            if not i or (day - dates[i - 1]).days > gap:
                break
            out.append(rows[i - 1][1])
        else:
            return out, dates[bisect_right(dates, days[-1]) - 1]
    return None


def fund_prices(days: list, gap: int):
    """(fondo, cierres, último día) del primer fondo que cubra todos los días (en orden), o (None, None, None)."""
    for ticker in FUNDS:
        if found := _index(ticker, days, gap):
            return ticker, *found
    return None, None, None


def compare(days: list, net: dict, values: dict, gap: int) -> dict:
    """`net`: lo aportado cada día (negativo si se retiró) y `values`: el valor de tus acciones al cierre.

    Se aporta el mismo importe y se retira la misma proporción de la cartera, no el mismo importe: si ganaste más
    que el índice, el fondo no habría alcanzado para tus retiros y su valor sería negativo."""
    ticker, prices, _ = fund_prices(days, gap)
    if prices is None:
        return {
            "reason": f"Sin comparación con el S&P 500: faltan cierres de {FUNDS[0]} en el periodo. Búscalo y "
            "ábrelo en Técnico para descargar su historial."
        }
    units, held, flows, gain = ZERO, [], [], ZERO
    for day, price in zip(days, prices, strict=True):
        moved = net.get(day, ZERO)
        if moved < 0:
            kept = values[day] / (values[day] - moved)
            moved = -units * price * (1 - kept)
        units += moved / price
        gain -= moved
        held.append(units * price)
        if moved:
            flows.append((day, float(-moved)))
    return {
        "ticker": ticker,
        "points": [{"date": d.isoformat(), "value": f"{v:.2f}"} for d, v in zip(days, held, strict=True)],
        "flows": [*flows, (days[-1], float(held[-1]))],
        "prices": prices,
        "end_value": held[-1],
        "gain": gain + held[-1],
        "twr_pct": (prices[-1] / prices[0] - 1) * 100,
        "reason": None,
    }
