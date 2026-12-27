"""Ficha de una emisora: reúne lo que ya calculan otros módulos. No escribe nada."""

from datetime import datetime

from rest_framework.exceptions import NotFound
from rest_framework.response import Response
from rest_framework.views import APIView

from modules.accounts.models import InvestmentAccount
from modules.fundamentals.multiples import comparables, for_instrument, price_of
from modules.fundamentals.statements import history
from modules.instruments.models import InstrumentIdentifier
from modules.portfolio.broker_costs import fee_rates
from modules.portfolio.dashboard import build_dashboard, report_dashboard
from modules.portfolio.documented import covered_pdf_trades
from modules.portfolio.models import Transaction
from modules.portfolio.results import issuer_result
from modules.technical.alerts_api import _data as _alert
from modules.technical.models import PriceAlert, WatchlistEntry
from modules.valuations.api import _summary as valuation_summary
from modules.valuations.fair_value import plain
from modules.valuations.models import Valuation

from .decision import decision
from .models import InvestmentThesis
from .performance import performance
from .price_range import combined, held_row, locate, shown
from .thesis_api import _summary as thesis_summary

MAX_ROWS = 100


def _instrument(ticker: str):
    ids = (
        InstrumentIdentifier.objects.filter(
            kind="TICKER", value__iexact=ticker, instrument__research_only=False
        )
        .order_by()
        .values_list("instrument_id", flat=True)
        .distinct()[:2]
    )
    if len(ids) != 1:
        raise NotFound("Emisora no encontrada." if not ids else "El símbolo corresponde a varias emisoras.")
    return (
        InstrumentIdentifier.objects.select_related("instrument")
        .filter(instrument_id=ids[0])
        .first()
        .instrument
    )


def _position(user, ticker: str) -> dict:
    """La misma fuente que el portafolio: el último reporte de GBM y, si no lo hay, el libro."""
    report = report_dashboard(user)
    dashboard = report or build_dashboard(user)
    row = combined([p for p in dashboard["positions"] if p["ticker"].upper() == ticker])
    return {
        "held": row,
        "source": "reporte" if report else "libro",
        "as_of": report["report"]["as_of"] if report else None,
    }


def _movements(user, instrument) -> list:
    rows = [
        {"date": t.executed_at, "operation": t.operation, "quantity": t.quantity, "price": t.price_per_unit,
         "currency": t.currency, "origin": t.origin}
        for t in Transaction.objects.filter(
            account__owner=user, instrument=instrument, status=Transaction.Status.CONFIRMED
        )
    ]  # fmt: skip
    ticker_ids = set(instrument.identifiers.filter(kind="TICKER").values_list("value", flat=True))
    accounts = InvestmentAccount.objects.filter(owner=user).values_list("id", flat=True)
    rows += [
        {"date": datetime.fromisoformat(e["executed_at"]), "operation": e["operation"], "quantity": e["quantity"],
         "price": e["price"], "currency": e["currency"], "origin": "PDF_COVERED"}
        for _, e in covered_pdf_trades(user, list(accounts))
        if e["ticker"] in ticker_ids
    ]  # fmt: skip
    return sorted(rows, key=lambda r: r["date"], reverse=True)


def _range(user, instrument, ticker: str, price, held: dict | None) -> dict:
    """Rango de 52 semanas. Si la tienes, con el precio y el costo de «Tu posición»; si no, con el último precio."""
    if held:
        row = held_row(held, instrument.id)
    else:
        value, currency, day, _ = price or (None, instrument.currency, None, None)
        row = {"ticker": ticker, "currency": currency, "instrument_id": instrument.id, "price": value, "day": day,
               "average_cost": None}  # fmt: skip
    return shown(locate([row], fee_rates(user) if held else {})[0])


class SheetView(APIView):
    def get(self, request):
        ticker = str(request.query_params.get("ticker", "")).strip().upper()
        instrument = _instrument(ticker)
        price = price_of(instrument)
        movements = _movements(request.user, instrument)
        position = _position(request.user, ticker)
        return Response(
            plain(
                {
                    "instrument_id": instrument.id,
                    "ticker": ticker,
                    "name": instrument.name,
                    "asset_class": instrument.asset_class,
                    "watched": WatchlistEntry.objects.filter(
                        user=request.user, instrument=instrument
                    ).exists(),
                    "alerts": [
                        _alert(a)
                        for a in PriceAlert.objects.filter(
                            user=request.user, instrument=instrument, active=True
                        ).select_related("instrument")
                    ],
                    "price": None
                    if price is None
                    else {"value": price[0], "currency": price[1], "date": price[2], "provider": price[3]},
                    "position": position,
                    "range": _range(request.user, instrument, ticker, price, position["held"]),
                    "decision": decision(request.user, instrument, ticker, price),
                    "result": issuer_result(request.user, instrument),
                    "movements": movements[:MAX_ROWS],
                    "movements_total": len(movements),
                    "performance": performance(instrument, ticker),
                    "multiples": for_instrument(instrument, ticker),
                    "financials": history(instrument),
                    "comparables": comparables(instrument, ticker),
                    "valuations": [
                        valuation_summary(v)
                        for v in Valuation.objects.filter(user=request.user, instrument=instrument)[:10]
                    ],
                    "theses": [
                        thesis_summary(t)
                        for t in InvestmentThesis.objects.filter(user=request.user, instrument=instrument)[
                            :10
                        ]
                    ],
                }
            )
        )
