"""Evalúa las alertas activas de todos los usuarios. Sin opciones usa solo los datos guardados.

`--actualizar` pide antes el precio de las emisoras que tengan una alerta de precio activa (solo se envía el símbolo).
Las alertas de señal usan las velas guardadas: para datos nuevos corre refresh_price_history.
`--avisos` imprime una línea por alerta disparada (título, tabulador, texto); la usa avisos.ps1."""

import os

from django.core.management.base import BaseCommand

from modules.instruments.models import InstrumentIdentifier
from modules.pricing.providers import TwelveDataProvider, YahooProvider
from modules.pricing.refresh import refresh_prices
from modules.technical.alerts import describe, evaluate
from modules.technical.models import PriceAlert


def _providers() -> list:
    chain = []
    if key := os.getenv("TWELVE_DATA_API_KEY", "").strip():
        chain.append(TwelveDataProvider(key))
    if os.getenv("YAHOO_FALLBACK", "true").strip().lower() not in {"0", "false", "no", "off"}:
        chain.append(YahooProvider())
    return chain


class Command(BaseCommand):
    help = "Dispara las alertas cuya condición ya se cumple."

    def add_arguments(self, parser):
        parser.add_argument(
            "--actualizar", action="store_true", help="Pide antes los precios de las alertas."
        )
        parser.add_argument("--avisos", action="store_true", help="Una línea por alerta disparada.")

    def handle(self, *args, **opts):
        active = list(PriceAlert.objects.filter(active=True).select_related("instrument", "user"))
        if opts["actualizar"]:
            self._refresh(active)
        fired = evaluate(active)
        if opts["avisos"]:
            for a in fired:
                self.stdout.write("\t".join(describe(a)))
            return
        self.stdout.write(f"Alertas evaluadas: {len(active)} · disparadas: {len(fired)}.")
        for a in fired:
            self.stdout.write(f"  [{a.user.get_username()}] " + " · ".join(describe(a)))

    def _refresh(self, active):
        ids = {a.instrument_id for a in active if a.kind != PriceAlert.Kind.SIGNAL}
        rows = InstrumentIdentifier.objects.filter(kind="TICKER", instrument_id__in=ids).select_related(
            "instrument"
        )
        tickers = {r.value.upper(): r.instrument for r in rows}
        chain = _providers()
        if not tickers or not chain:  # sin alertas de precio no se consulta a nadie
            return
        for ticker, error in refresh_prices(chain, tickers)["failed"].items():
            self.stderr.write(f"{ticker}: {error}")
