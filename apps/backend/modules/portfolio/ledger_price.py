"""El último precio de cada emisora en la base de los títulos del libro.

Los títulos del libro solo cambian cuando se registra un split. Multiplicarlos por un precio de la otra base inventa una
ganancia o una pérdida. Si el split está registrado y el precio es anterior, el precio se divide. Si los cierres muestran
un split que el libro no tiene, o el precio salta como un split que los cierres aún no muestran, no hay precio y se dice
por qué: ajustar los títulos por cuenta propia podría contar dos veces lo que ya se registró de otra forma.
"""

from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from typing import NamedTuple

from modules.pricing.history_models import DailyClose
from modules.pricing.models import MarketPrice
from modules.pricing.services import latest_price

from .fiscal import MX
from .models import StockSplit, TaxLot, Transaction

ONE = Decimal(1)
SAME_SPLIT = timedelta(days=10)  # la fecha que se registra puede no ser la del primer cierre nuevo
FRESH = timedelta(days=7)  # con un cierre más viejo, un salto así puede ser un movimiento real


def _day(moment) -> date:
    return moment.astimezone(MX).date()


class Quote(NamedTuple):
    price: Decimal | None  # en la base del libro
    factor: Decimal  # precio del libro entre precio observado
    observed: MarketPrice | None
    reason: str | None


class LedgerPrices:
    """Precios de lo que tiene el usuario. Lee cada emisora una sola vez."""

    def __init__(self, user):
        confirmed = Transaction.Status.CONFIRMED
        self._splits, self._since, self._market = defaultdict(list), {}, {}
        self._closes: dict = {}
        for s in StockSplit.objects.filter(account__owner=user, status=confirmed):
            self._splits[s.account_id, s.instrument_id].append((_day(s.effective_at), s.ratio))
        lots = TaxLot.objects.filter(
            account__owner=user, transaction__status=confirmed, quantity_remaining__gt=0
        )
        for account, instrument, acquired in lots.values_list("account_id", "instrument_id", "acquired_at"):
            key, day = (account, instrument), _day(acquired)
            self._since[key] = min(day, self._since.get(key, day))

    def of(self, instrument, account_id=None) -> Quote:
        """Sin `account_id`, el de todas las cuentas que la tienen: si no comparten base, no hay precio."""
        observed, events, last = self._read(instrument)
        if observed is None:
            return Quote(None, ONE, None, "falta el precio")
        accounts = [account_id] if account_id else [a for a, i in self._since if i == instrument.id] or [None]
        found = [self._quote(observed, events, last, (a, instrument.id)) for a in accounts]
        unclear = next((q for q in found if q.reason), None)
        if unclear:
            return unclear
        if len({q.factor for q in found}) > 1:
            return Quote(None, ONE, observed, "un split está registrado solo en una de tus cuentas")
        return found[0]

    def on(self, instrument, account_id, day: date) -> Decimal | None:
        """El cierre de ese día en la base del libro. None si ese día no hay cierre o el precio no se puede usar."""
        if self.of(instrument, account_id).reason:
            return None
        if day not in self._closes:
            from modules.technical.models import TechnicalClose  # Técnico usa las posiciones del portafolio

            found = self._closes[day] = {}
            for model in (DailyClose, TechnicalClose):  # el mismo día manda el cierre de Técnico
                found.update(model.objects.filter(date=day).values_list("instrument_id", "close"))
        close = self._closes[day].get(instrument.id)
        events = self._read(instrument)[1]
        return None if close is None else close * self._factor((account_id, instrument.id), events, day)

    def _factor(self, key, events, day: date) -> Decimal:
        factor = ONE
        for when, ratio in self._splits.get(key, []):
            # Si los cierres ya muestran ese split antes del precio, la fecha registrada solo va unos días tarde.
            if when > day and not any(event <= day and when - event <= SAME_SPLIT for event, _ in events):
                factor /= ratio
        return factor

    def _read(self, instrument):
        from modules.technical.models import TechnicalClose  # Técnico usa las posiciones del portafolio
        from modules.technical.split_view import split_events

        if instrument.id not in self._market:
            observed, events, last = latest_price(instrument), [], None
            since = min((d for (_, i), d in self._since.items() if i == instrument.id), default=None)
            if observed and since:
                events = split_events(instrument.id, since)
                closes = [
                    row
                    for model in (DailyClose, TechnicalClose)
                    if (
                        row := model.objects.filter(
                            instrument_id=instrument.id, date__lte=_day(observed.observed_at)
                        )
                        .order_by("-date", "-id")
                        .values_list("date", "close")
                        .first()
                    )
                ]
                last = max(closes, key=lambda r: r[0], default=None)
            self._market[instrument.id] = observed, events, last
        return self._market[instrument.id]

    def _quote(self, observed, events, last, key) -> Quote:
        day, registered = _day(observed.observed_at), self._splits.get(key, [])
        for event, _ in events:
            if (
                self._since.get(key, date.max) < event <= day
                and not any(abs(event - when) <= SAME_SPLIT for when, _ in registered)
            ):  # fmt: skip
                return Quote(
                    None, ONE, observed, f"hubo un split el {event:%d/%m/%Y} que falta registrar en tu libro"
                )
        if last and observed.provider != "MANUAL" and day - last[0] <= FRESH and observed.price > 0:
            expected = last[1]
            for when, ratio in registered:
                if last[0] < when <= day:
                    expected /= ratio
            if _looks_like_split(observed.price, last[1]) and _looks_like_split(observed.price, expected):
                return Quote(
                    None, ONE, observed, "su último precio salta como en un split que falta confirmar con los cierres"
                )  # fmt: skip
        factor = self._factor(key, events, day)
        return Quote(observed.price * factor, factor, observed, None)


def _looks_like_split(price: Decimal, close: Decimal) -> bool:
    from modules.technical.split_view import trade_split_ratio

    return close > 0 and trade_split_ratio(price, close) not in (None, ONE)
