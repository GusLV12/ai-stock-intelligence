"""Último precio guardado de una emisora, sin consultar la red.

Hay tres tablas con precios: observaciones (`MarketPrice`), cierres de Quant (`DailyClose`) y cierres de Técnico
(`TechnicalClose`). Gana la observación más reciente; así todas las pantallas parten del mismo dato.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from decimal import Decimal

from django.utils import timezone

from modules.pricing.history_models import DailyClose
from modules.pricing.models import MarketPrice

from .models import TechnicalClose

# Un cierre diario se conoce al terminar la sesión: hora aproximada del cierre de EE. UU.
SESSION_END = time(21, 0)


@dataclass(frozen=True)
class Quote:
    price: Decimal
    currency: str
    provider: str
    observed_at: datetime
    kind: str
    close_date: date | None = None  # solo los cierres diarios

    @property
    def day(self) -> date:
        """Fecha de la sesión o, si es una observación, el día en México."""
        return self.close_date or timezone.localtime(self.observed_at).date()


def latest_quote(instrument, as_of: date | None = None) -> Quote | None:
    """Con `as_of`, solo lo observado hasta ese día: nunca un precio posterior."""
    prices = MarketPrice.objects.filter(instrument=instrument)
    if as_of:
        prices = prices.filter(observed_at__date__lte=as_of)
    seen = []
    if mp := prices.first():
        seen.append(Quote(mp.price, mp.currency, mp.provider, mp.observed_at, "MarketPrice"))
    for model in (DailyClose, TechnicalClose):
        closes = model.objects.filter(instrument=instrument)
        if as_of:
            closes = closes.filter(date__lte=as_of)
        if row := closes.order_by("-date", "-id").first():
            at = datetime.combine(row.date, SESSION_END, UTC)
            seen.append(Quote(row.close, row.currency, row.provider, at, model.__name__, row.date))
    return max(seen, key=lambda q: q.observed_at, default=None)
