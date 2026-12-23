"""Pone en una sola base los cierres guardados antes y después de un split, al leerlos.

El cierre guardado nunca se modifica, pero `adj_close` sí se actualiza hacia atrás en cada descarga. Tras un split 2:1
las velas viejas quedan en la base anterior (cierre 100, ajustado 50) y las nuevas en la actual (50 y 50): sin esto,
la gráfica, los indicadores y el riesgo verían una caída del 50 % que no existió.

Un cambio de base exige las dos evidencias: la razón ajustado/cierre salta en una proporción de split y el cierre
salta al revés en la misma medida. Un dividendo extraordinario o una caída real no cumplen ambas.
"""

from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from modules.pricing.history_models import DailyClose

from .models import TechnicalClose

BASE = (1.5, 2.5)  # 3:2 y 5:2; las demás proporciones son enteras
SNAP = 0.03  # el ajuste por dividendos de ese día aleja un poco la razón del número exacto
MOVE = 0.25  # variación real del precio admitida el día del cambio
DAY_MOVE = 0.1  # distancia admitida entre el precio de una operación y el cierre de su mismo día
JUMP = Decimal("1.4")  # a partir de aquí un precio nuevo no se parece al último cierre guardado


def _split_ratio(jump: float) -> float | None:
    """Proporción de split más cercana a `jump` (2.0 = 2:1, 0.1 = inverso 1:10) o None."""
    size = jump if jump >= 1 else 1 / jump
    nearest = min((*BASE, max(2, round(size))), key=lambda r: abs(size / r - 1))
    if abs(size / nearest - 1) > SNAP:
        return None
    return nearest if jump >= 1 else 1 / nearest


def split_factors(rows: list[tuple[float, float | None]]) -> list[float]:
    """`rows`: (cierre, cierre ajustado) por fecha. Devuelve por cuánto multiplicar el precio de cada vela para
    llevarla a la base de la más reciente (1.0 si no hubo cambio)."""
    factors, factor = [1.0] * len(rows), 1.0
    for i in range(len(rows) - 1, 0, -1):
        (close, adj), (before, adj_before) = rows[i], rows[i - 1]
        if adj and adj_before and before:
            ratio = _split_ratio((adj / close) / (adj_before / before))
            if ratio is not None and abs(close / before * ratio - 1) <= MOVE:
                factor /= ratio
        factors[i - 1] = factor if abs(factor - 1) > 1e-9 else 1.0
    return factors


def trade_split_ratio(price: Decimal, close: Decimal) -> Decimal | None:
    """Por cuánto multiplicar los títulos de una operación para llevarlos a la base de `close`, el cierre de ese día.

    El proveedor entrega ya divididos los cierres de una emisora que se descargan después de su split: lo pagado
    entonces queda a 2, 4 o 10 veces el cierre. 1 si se parecen; None si la diferencia no es la de un split claro."""
    jump = float(price / close)
    size = max(jump, 1 / jump) if jump else 0
    if 0 < size < JUMP:
        return Decimal(1)
    nearest = min((*BASE, max(2, round(size))), key=lambda r: abs(size / r - 1))
    if abs(size / nearest - 1) > DAY_MOVE:
        return None
    exact = Decimal(str(nearest))
    return exact if jump > 1 else 1 / exact


def split_events(instrument_id: int, since: date) -> list[tuple[date, Decimal]]:
    """Splits posteriores a `since` que se ven en los cierres guardados: (primer día en la base nueva, proporción).
    La proporción multiplica los títulos y divide el precio: 2 en un 2:1, 0.1 en un inverso 1:10."""
    providers = defaultdict(dict)
    for model in (DailyClose, TechnicalClose):  # el mismo día manda el cierre de Técnico
        for provider, day, close, adj in model.objects.filter(
            instrument_id=instrument_id, date__gte=since - timedelta(days=15)
        ).values_list("provider", "date", "close", "adj_close"):
            providers[provider][day] = (float(close), adj and float(adj))
    if not providers:
        return []
    rows = max(providers.values(), key=len)
    days = sorted(rows)
    factors = split_factors([rows[d] for d in days])
    out = []
    for i in range(1, len(days)):
        ratio = factors[i] / factors[i - 1]
        if days[i] > since and abs(ratio - 1) > 1e-6:
            exact = Decimal(round(max(ratio, 1 / ratio) * 2)) / 2
            out.append((days[i], exact if ratio > 1 else 1 / exact))
    return out


def split_ratio(instrument_id: int, since: date, until: date) -> Decimal:
    """Proporción acumulada de los splits con `since` < fecha <= `until` (1 si no hubo)."""
    total = Decimal(1)
    for day, ratio in split_events(instrument_id, since):
        if day <= until:
            total *= ratio
    return total


def unexplained_jump(instrument_id: int, price: Decimal, kind: str) -> date | None:
    """Fecha del último cierre guardado si el precio del momento difiere tanto de él que puede haber un split que el
    historial todavía no muestra. No lo confirma: también puede ser un movimiento real."""
    if kind != "MarketPrice":
        return None
    rows = [
        r
        for model in (DailyClose, TechnicalClose)
        if (r := model.objects.filter(instrument_id=instrument_id).order_by("-date", "-id").first())
    ]
    if not rows:
        return None
    last = max(rows, key=lambda r: r.date)
    return last.date if max(price / last.close, last.close / price) >= JUMP else None
