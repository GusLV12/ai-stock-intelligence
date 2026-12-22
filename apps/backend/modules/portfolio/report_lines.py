"""Líneas de un reporte de posiciones en la base de precio actual.

El reporte dice cuántos títulos había en su fecha. Si después hubo un split que ya se ve en los cierres guardados, los
títulos se multiplican y el costo y el precio por título se dividen: el costo total y el valor no cambian. El reporte
guardado no se modifica.
"""

import copy
from collections import defaultdict
from decimal import Decimal

from django.utils import timezone

from modules.instruments.models import InstrumentIdentifier
from modules.technical.split_view import split_events

STEP = Decimal("1e-10")  # la precisión con que se guarda el reporte


def ticker_ids() -> dict[str, set[int]]:
    found = defaultdict(set)
    for ident in InstrumentIdentifier.objects.filter(kind="TICKER"):
        found[ident.value.upper()].add(ident.instrument_id)
    return found


def current_lines(lines, as_of) -> list:
    """Copias de `lines` con `split_ratio` (None si no hubo) y `split_day`. Un símbolo ambiguo se deja igual."""
    ids_by_ticker, since, out = ticker_ids(), timezone.localtime(as_of).date(), []
    for original in lines:
        line = copy.copy(original)
        line.split_ratio, line.split_day = None, None
        ids = ids_by_ticker.get(line.ticker.upper(), set())
        events = split_events(next(iter(ids)), since) if len(ids) == 1 else []
        ratio = Decimal(1)
        for day, step in events:
            ratio, line.split_day = ratio * step, day
        if ratio != 1:
            line.split_ratio = ratio
            line.quantity = (line.quantity * ratio).quantize(STEP)
            for field in ("average_cost", "market_price"):
                if (value := getattr(line, field)) is not None:
                    setattr(line, field, (value / ratio).quantize(STEP))
        out.append(line)
    return out
