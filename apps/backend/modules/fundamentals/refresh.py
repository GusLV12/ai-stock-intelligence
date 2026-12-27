"""Pone al día los estados financieros del catálogo y el tipo de cambio que necesitan los que no informan en dólares.

La SEC manda si el usuario definió SEC_CONTACT; si no, o si no cubre a la emisora, se usa Yahoo (respetando su
interruptor de Ajustes). Lo que venga de la SEC, de un CSV o capturado a mano nunca se reemplaza con datos de Yahoo.
"""

import os
import time
from datetime import timedelta

from django.core.cache import cache
from django.db.models import F, Q
from django.utils import timezone

from modules.core.preferences import YAHOO_OFF, yahoo_enabled
from modules.instruments.known import ADR_RATIO
from modules.instruments.models import Instrument
from modules.pricing.models import FxRate
from modules.pricing.providers import ProviderError, ProviderRateLimit, YahooProvider
from modules.pricing.services import record_fx

from . import sec, yahoo
from .models import FinancialYear, StatementCheck, TrailingFigures
from .services import FundamentalsError, import_financials

EVERY = timedelta(days=30)  # un informe anual sale una vez al año: no hace falta preguntar más seguido
FX_EVERY = timedelta(days=1)
FX_RETRY_SECONDS = 3600


def due(before=None):
    """Acciones y ADR del catálogo cuyos estados no se consultan desde `before` (por omisión, hace 30 días)."""
    before = before or timezone.now() - EVERY
    return (
        Instrument.objects.filter(asset_class__in=("STOCK", "ADR"), research_only=False, identifiers__kind="TICKER")
        .filter(Q(statement_check=None) | Q(statement_check__checked_at__lt=before) | Q(statement_check__trailing=False))
        .distinct()
        .order_by(F("statement_check__checked_at").asc(nulls_first=True), "id")
    )  # fmt: skip


def _without_foreign_years(instrument, rows: list[dict]) -> list[dict]:
    """Quita los ejercicios que ya vienen de otra fuente."""
    taken = set(
        FinancialYear.objects.filter(instrument=instrument)
        .exclude(source=yahoo.SOURCE)
        .values_list("fiscal_year", flat=True)
    )
    return [r for r in rows if r["fiscal_year"] not in taken]


def _save_trailing(instrument, payload) -> None:
    """Lo último que se sepa. Si Yahoo ya no lo da se conserva: con el tiempo deja de usarse por viejo."""
    if found := yahoo.trailing_figures(payload):
        TrailingFigures.objects.update_or_create(
            instrument=instrument, defaults={**found, "source": yahoo.SOURCE, "fetched_at": timezone.now()}
        )


def load(instrument, provider, sec_client=None) -> str:
    """Trae y guarda los estados de una emisora. Devuelve por qué no hay, o vacío. Un fallo pasajero se lanza."""
    tickers = list(instrument.identifiers.filter(kind="TICKER").values_list("value", flat=True)[:2])
    reason = "" if len(tickers) == 1 else "Tiene más de un símbolo."
    done = bool(reason)
    if not done and sec_client:
        try:
            import_financials(
                sec.annual_rows(tickers[0], sec_client.company_facts(tickers[0]), years=5), "SEC_EDGAR"
            )
            done = True
        except (sec.SecError, FundamentalsError):
            pass  # se intenta con Yahoo
        if done and yahoo_enabled():  # la SEC solo da los ejercicios completos
            try:
                _save_trailing(instrument, provider.fetch_statements(tickers[0], yahoo.TYPES))
            except ProviderError as exc:
                if exc.transient:
                    raise
    if not done and not yahoo_enabled():
        reason, done = YAHOO_OFF, True
    if not done:
        try:
            payload = provider.fetch_statements(tickers[0], yahoo.TYPES)
            rows = yahoo.annual_rows(tickers[0], payload)
            _save_trailing(instrument, payload)
            if instrument.asset_class == "ADR" and (ratio := ADR_RATIO.get(tickers[0].upper())):
                rows = [{**r, "adr_ratio": ratio} for r in rows]
            if rows := _without_foreign_years(instrument, rows):
                import_financials(rows, yahoo.SOURCE)
        except ProviderError as exc:
            if exc.transient:
                raise
            reason = str(exc)
        except FundamentalsError as exc:
            reason = "Yahoo dio datos que no cuadran: " + "; ".join(e["error"] for e in exc.errors[:2])
    StatementCheck.objects.update_or_create(
        instrument=instrument,
        defaults={"checked_at": timezone.now(), "reason": reason[:200], "trailing": True},
    )
    return reason


def refresh_fx(provider) -> None:
    """Dólar frente a las otras monedas en que informan las emisoras del catálogo."""
    if not yahoo_enabled():
        return
    currencies = (
        FinancialYear.objects.exclude(currency="USD")
        .filter(instrument__currency="USD", instrument__research_only=False)
        .order_by()
        .values_list("currency", flat=True)
        .distinct()
    )
    for currency in currencies:
        recent = FxRate.objects.filter(
            base="USD", quote=currency, provider=yahoo.SOURCE, created_at__gte=timezone.now() - FX_EVERY
        )
        # En fin de semana Yahoo repite la misma observación: sin el freno se preguntaría en cada visita.
        if not recent.exists() and cache.add(f"fx-{currency}", 1, FX_RETRY_SECONDS):
            rate, observed = provider.fetch_usd_rate(currency)
            record_fx("USD", currency, rate, yahoo.SOURCE, observed)


def sec_client():
    return sec.SecClient() if (os.getenv("SEC_CONTACT") or "").strip() else None


def run_batch(limit: int, before=None, provider=None) -> dict:
    """Atiende hasta `limit` emisoras. `stopped` trae el fallo pasajero que obligó a parar, y `retry_after` cuántos
    segundos esperar si fue el límite de consultas."""
    provider, client = provider or YahooProvider(), sec_client()
    out = {"done": 0, "stopped": None, "retry_after": 0}
    if client is None and not yahoo_enabled():
        return {**out, "stopped": YAHOO_OFF, "remaining": due(before).count()}
    try:
        for instrument in due(before)[:limit]:
            load(instrument, provider, client)
            out["done"] += 1
        if not due(before).exists():
            refresh_fx(provider)
    except ProviderError as exc:
        out |= {
            "stopped": str(exc),
            "retry_after": exc.retry_after if isinstance(exc, ProviderRateLimit) else 0,
        }
    out["remaining"] = due(before).count()
    return out


def run_all(provider=None, sleep=time.sleep) -> dict:
    """Todo lo pendiente, esperando cuando se agota el límite por minuto. Para el trabajo en segundo plano."""
    provider, done = provider or YahooProvider(), 0
    while True:
        out = run_batch(100, provider=provider)
        done += out["done"]
        if not out["retry_after"]:
            return {**out, "done": done}
        sleep(out["retry_after"] + 1)
