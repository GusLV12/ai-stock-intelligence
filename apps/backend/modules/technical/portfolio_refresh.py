"""Actualiza velas técnicas de cartera sin escribir en las series de Quant Lab."""

import logging
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.core.cache import cache
from django.db import IntegrityError, OperationalError, transaction
from django.utils import timezone

from modules.core.preferences import auto_refresh, yahoo_enabled
from modules.instruments.models import Instrument, InstrumentIdentifier
from modules.intelligence.holdings import load_holdings
from modules.portfolio.benchmark import FUNDS
from modules.portfolio.models import Transaction
from modules.pricing.history import refresh_history
from modules.pricing.history_models import DailyClose
from modules.pricing.providers import ProviderError, ProviderRateLimit, YahooProvider

from .models import MarketIdentity, PortfolioHistoryRun, PriceAlert, TechnicalClose, WatchlistEntry
from .search_api import _normal_market

KINDS = ("STOCK", "ETF", "ADR")
CATCH_UP_SECONDS = 1800
US_MARKETS = {"NMS", "NGM", "NCM", "NYQ", "PCX", "ASE", "BTS"}
logger = logging.getLogger(__name__)
NY, READY = ZoneInfo("America/New_York"), time(18)  # a esa hora el cierre del día ya está publicado


class RefreshCancelled(Exception):
    """La ejecución perdió el permiso para actualizar la corrida."""


def create_run(user, source="manual", schedule_date=None):
    # Solo se recuperan trabajos que no han actualizado su progreso durante 30 minutos.
    PortfolioHistoryRun.objects.filter(
        user=user, status="running", updated_at__lt=timezone.now() - timedelta(minutes=30)
    ).update(status="interrupted", finished_at=timezone.now())
    try:
        with transaction.atomic():
            return PortfolioHistoryRun.objects.create(
                user=user, source=source, schedule_date=schedule_date
            ), True
    except IntegrityError:
        return PortfolioHistoryRun.objects.filter(user=user, status="running").first(), False


def last_session(now=None):
    """Día de la última sesión ya publicada. No conoce los asuetos: ese día solo se descarga de más."""
    now = (now or timezone.now()).astimezone(NY)
    day = now.date() if now.time() >= READY else now.date() - timedelta(days=1)
    while day.weekday() > 4:
        day -= timedelta(days=1)
    return day


def is_due(user, now=None) -> bool:
    """Si falta una actualización posterior a la última sesión."""
    day = last_session(now)
    done = PortfolioHistoryRun.objects.filter(user=user, started_at__gte=datetime.combine(day, READY, NY))
    return not done.exclude(status__in=("failed", "interrupted")).exists()


def _portfolio(user):
    ids = {
        holding.instrument_id
        for holding in load_holdings(user)["holdings"]
        if holding.instrument_id is not None
    }
    if ids:  # y el fondo con el que se compara tu evolución, aunque no lo tengas
        funds = InstrumentIdentifier.objects.filter(kind="TICKER", value=FUNDS[0], instrument__currency="USD")
        ids |= set(funds.values_list("instrument_id", flat=True)[:1])
    # y lo que ya vendiste: «Cómo te ha ido al vender» lo compara con su cierre de hoy
    ids |= set(
        Transaction.objects.filter(
            account__owner=user,
            operation=Transaction.Operation.SELL,
            status=Transaction.Status.CONFIRMED,
        ).values_list("instrument_id", flat=True)
    )
    ids |= set(WatchlistEntry.objects.filter(user=user).values_list("instrument_id", flat=True))
    # y lo que tiene una alerta activa: sin precios nuevos no avisaría nunca
    ids |= set(PriceAlert.objects.filter(user=user, active=True).values_list("instrument_id", flat=True))
    return list(
        Instrument.objects.filter(id__in=ids, asset_class__in=KINDS)
        .order_by("id")
        .prefetch_related("identifiers")
    )


def _load_one(provider, ident, run_id=None, lease=None):
    symbol, instrument = ident.value.upper(), ident.instrument
    # Un ticker repetido puede referirse a otra bolsa. Exigir vínculo explícito si hay ambigüedad.
    matches = (
        InstrumentIdentifier.objects.filter(kind="TICKER", value__iexact=symbol)
        .values("instrument_id")
        .distinct()
        .count()
    )
    identity = MarketIdentity.objects.filter(instrument=instrument, symbol__iexact=symbol).first()
    if matches > 1 and identity is None:
        raise ProviderError("Símbolo ambiguo: confirma primero su identidad de mercado en el buscador.")
    meta = provider._meta(symbol)
    market = _normal_market(meta.get("exchangeName"))
    expected = _normal_market(identity.market if identity else instrument.market)
    if (
        str(meta.get("symbol", "")).upper().replace(".", "-") != symbol.replace(".", "-")
        or str(meta.get("currency", "")).upper() != instrument.currency
        or (expected not in {"USA (GBM)", "US"} and market != expected)
        or (expected in {"USA (GBM)", "US"} and market not in US_MARKETS)
    ):
        raise ProviderError("No coincide el símbolo, mercado o moneda del proveedor.")
    data = provider.fetch_history(symbol, "5y")
    if data["currency"] != instrument.currency or not data["bars"]:
        raise ProviderError("Historial vacío o moneda incompatible.")
    legacy = DailyClose.objects.filter(instrument=instrument)
    technical = TechnicalClose.objects.filter(instrument=instrument)
    prior_count = max(legacy.count(), technical.count())
    dates = [
        x
        for x in (
            legacy.order_by("-date").values_list("date", flat=True).first(),
            technical.order_by("-date").values_list("date", flat=True).first(),
        )
        if x
    ]
    prior_last = max(dates) if dates else None
    if len(data["bars"]) < min(prior_count, 1000) or (prior_last and data["bars"][-1][0] < prior_last):
        raise ProviderError("Historial insuficiente o anterior al ya guardado; se conserva el existente.")

    class Loaded:
        name = provider.name

        def fetch_history(self, *_args):
            return data

    with transaction.atomic():
        if (
            run_id is not None
            and not PortfolioHistoryRun.objects.select_for_update()
            .filter(pk=run_id, status="running", started_at=lease)
            .exists()
        ):
            raise RefreshCancelled()
        result = refresh_history(Loaded(), "5y", {symbol: instrument}, close_model=TechnicalClose)
    if result["failed"]:
        raise ProviderError("No se pudo guardar el historial técnico.")
    return {
        "ticker": symbol,
        "status": "updated" if symbol in result["saved"] else "unchanged",
        "last_bar": data["bars"][-1][0].isoformat(),
        "provider": provider.name,
    }


def follow(user, instrument, provider=None) -> None:
    """Agrega la emisora a seguimiento y, si es nueva, pone al día sus cierres."""
    _, created = WatchlistEntry.objects.get_or_create(user=user, instrument=instrument)
    if created:
        catch_up(instrument, provider)


def catch_up(instrument, provider=None) -> None:
    """Trae en este momento los cierres de una emisora si están atrasados. Que falle la descarga no detiene nada: las
    pantallas dicen de qué día es el cierre y se reintenta con los de la cartera."""
    if not (auto_refresh() and yahoo_enabled()):
        return
    idents = list(instrument.identifiers.filter(kind="TICKER").select_related("instrument"))
    fresh = any(
        model.objects.filter(instrument=instrument, date__gte=last_session()).exists()
        for model in (DailyClose, TechnicalClose)
    )
    if fresh or len(idents) != 1 or instrument.asset_class not in KINDS:
        return
    # Tras un asueto el cierre «falta» todo el día: sin esto, cada alerta gastaría otra consulta del límite.
    if not cache.add(f"catch-up-{instrument.pk}", 1, CATCH_UP_SECONDS):
        return
    try:
        _load_one(provider or YahooProvider(include_closed_today=True), idents[0])
    except (ProviderError, OperationalError):
        logger.info("Sin cierres nuevos al empezar a vigilar una emisora")


def execute_run(run_id, provider=None):
    run = PortfolioHistoryRun.objects.select_related("user").get(pk=run_id)
    if run.status != "running":
        return
    if (
        provider is None and not yahoo_enabled()
    ):  # se apagó entre la petición y el trabajo, o es el programado
        PortfolioHistoryRun.objects.filter(pk=run.pk).update(status="failed", finished_at=timezone.now())
        return
    provider = provider or YahooProvider(include_closed_today=True)
    instruments = _portfolio(run.user)
    current_ids = {str(ins.pk) for ins in instruments}
    current_tickers = {
        ident.value.upper()
        for ins in instruments
        for ident in ins.identifiers.all()
        if ident.kind == "TICKER"
    }
    results = [
        item
        for item in run.results
        if (
            str(item["instrument_id"]) in current_ids
            if item.get("instrument_id")
            else item.get("ticker", "").upper() in current_tickers
        )
    ]
    previous = {str(item.get("instrument_id") or item.get("ticker", "")).upper(): item for item in results}
    lease = run.started_at
    active = lambda: PortfolioHistoryRun.objects.filter(pk=run.pk, status="running", started_at=lease)
    if not active().update(total=len(instruments), results=results, updated_at=timezone.now()):
        return
    try:
        for instrument in instruments:
            if not active().exists():
                return
            entries = [entry for entry in instrument.identifiers.all() if entry.kind == "TICKER"]
            ticker = entries[0].value if entries else instrument.name
            old = previous.get(str(instrument.pk)) or previous.get(ticker.upper())
            if old and old.get("status") != "error":
                continue
            if old and old.get("attempts", 1) >= 3:
                continue
            try:
                if len(entries) != 1:
                    raise ProviderError("El instrumento no tiene un único ticker; requiere revisión.")
                ident = entries[0]
                try:
                    result = _load_one(provider, ident, run.pk, lease)
                except ProviderRateLimit as exc:
                    import time

                    time.sleep(exc.retry_after + 1)
                    result = _load_one(provider, ident, run.pk, lease)
            except RefreshCancelled:
                return
            except ProviderError as exc:
                result = {"ticker": ticker, "status": "error", "message": str(exc)}
            result["instrument_id"] = instrument.pk
            result["attempts"] = old.get("attempts", 1) + 1 if old else 1
            if old:
                results[results.index(old)] = result
            else:
                results.append(result)
            if not active().update(results=results, updated_at=timezone.now()):
                return
        run.status = "partial" if any(item.get("status") == "error" for item in results) else "completed"
    except Exception:
        run.status = "failed"
        raise
    finally:
        active().update(status=run.status, finished_at=timezone.now(), updated_at=timezone.now())
