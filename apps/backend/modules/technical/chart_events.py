"""Lo tuyo sobre el gráfico de una emisora: operaciones, dividendos, splits, costo promedio, Fair Value y tesis.

Solo lectura y siempre del usuario de la sesión. Nada se recalcula aquí: cada dato sale tal cual del libro contable,
de la última valuación guardada o del diario de tesis, con su fecha y su origen.
"""

from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from django.utils import timezone
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from modules.accounts.models import InvestmentAccount
from modules.core.requests import as_id
from modules.imports.models import PositionSnapshot
from modules.instruments.models import Instrument, InstrumentIdentifier
from modules.intelligence.thesis_models import InvestmentThesis
from modules.portfolio.documented import covered_pdf_trades
from modules.portfolio.models import CashEvent, StockSplit, Transaction
from modules.portfolio.report_lines import current_lines
from modules.portfolio.services import get_position
from modules.valuations.models import Valuation

from .split_view import split_ratio

# Mismo día que muestran Movimientos y Ventas. Las operaciones reales del libro se guardan a mediodía o al cierre de
# Nueva York, así que caen en su sesión; solo una estimada de un reporte descargado de noche podría cambiar de día.
MX = ZoneInfo("America/Mexico_City")
CONFIRMED = Transaction.Status.CONFIRMED


def _per_share(value, ratio) -> str | None:
    """Valor por acción guardado antes de un split, en la base de precio actual."""
    text = _n(value)
    return text if text is None or ratio == 1 else _n((Decimal(text) / ratio).quantize(Decimal("0.0001")))


def _n(value) -> str | None:
    """Decimal legible: sin ceros de relleno ni notación científica."""
    if value is None:
        return None
    try:
        value = Decimal(str(value))
    except InvalidOperation:
        return None
    if not value.is_finite():
        return None
    return format(value.normalize(), "f") if value != 0 else "0"


def _day(moment) -> str:
    return moment.astimezone(MX).date().isoformat()


def _unambiguous_tickers(instrument):
    values = InstrumentIdentifier.objects.filter(instrument=instrument, kind="TICKER").values_list(
        "value", flat=True
    )
    return {
        value.upper()
        for value in values
        if InstrumentIdentifier.objects.filter(kind="TICKER", value__iexact=value)
        .values("instrument_id")
        .distinct()
        .count()
        == 1
    }


def _position(user, instrument):
    """GBM usa la última fotografía; cuentas sin reporte usan lotes del libro."""
    tickers = _unambiguous_tickers(instrument)
    quantity = cost = Decimal(0)
    account_count = 0
    complete_cost = True
    ratio = None  # split posterior al reporte
    sources = set()
    observations = []
    for account in InvestmentAccount.objects.filter(owner=user):
        snap = None
        if account.broker == InvestmentAccount.Broker.GBM_USA:
            snap = PositionSnapshot.objects.filter(account=account).order_by("-as_of", "-id").first()
        if snap is not None and snap.lines.exists():
            if snap.cash_currency != instrument.currency:
                continue
            lines = [
                line for line in snap.lines.all() if line.ticker.upper() in tickers and line.quantity > 0
            ]
            if len(lines) != 1:
                continue
            line = current_lines(lines, snap.as_of)[0]
            ratio = line.split_ratio or ratio
            quantity += line.quantity
            if line.average_cost is None:
                complete_cost = False
            else:
                cost += line.quantity * line.average_cost
            sources.add("reporte GBM")
            observations.append(snap.as_of)
            account_count += 1
            continue
        pos = get_position(account, instrument)
        if pos.quantity > 0:
            quantity += pos.quantity
            cost += pos.cost_basis
            sources.add("libro contable")
            account_count += 1
    if not quantity:
        return None
    return {
        "quantity": _n(quantity),
        "average_cost": _n((cost / quantity).quantize(Decimal("0.0001"))) if complete_cost else None,
        "currency": instrument.currency,
        "accounts": account_count,
        "source": " y ".join(sorted(sources)),
        "report_as_of": _day(min(observations)) if observations else None,
        "split_ratio": _n(ratio),
    }


def _fair_value(user, instrument):
    """La valuación más reciente que guardaste para esta emisora, tal como se calculó."""
    saved = Valuation.objects.filter(user=user, instrument=instrument).order_by("-created_at", "-id")
    latest = saved.first()
    if latest is None:
        return None
    out = latest.output or {}
    value_range = out.get("valuation_range") or {}
    ratio = split_ratio(instrument.id, timezone.localtime(latest.created_at).date(), timezone.localdate())
    return {
        "id": latest.id,
        "label": latest.label,
        "model_version": latest.model_version,
        "created_at": latest.created_at,
        "evaluable": bool(out.get("evaluable")),
        "currency": out.get("currency"),
        "central_value": _per_share(out.get("central_value"), ratio),
        "low": _per_share(value_range.get("low"), ratio),
        "high": _per_share(value_range.get("high"), ratio),
        "market_price": _per_share(out.get("market_price"), ratio),
        "split_ratio": None if ratio == 1 else _n(ratio),
        "saved": saved.count(),
    }


class ChartEventsView(APIView):
    def get(self, request):
        raw = as_id(request.query_params.get("instrument_id"), "instrument_id")
        if raw is None:
            raise serializers.ValidationError({"instrument_id": "Indica un instrumento."})
        instrument = Instrument.objects.filter(pk=raw).first()
        if instrument is None:
            raise serializers.ValidationError({"instrument_id": "Instrumento desconocido."})
        user = request.user

        txs = Transaction.objects.filter(account__owner=user, instrument=instrument).select_related("account")
        trades = [
            {
                "id": f"T{t.id}", "date": _day(t.executed_at), "side": t.operation,
                "quantity": _n(t.quantity), "price": _n(t.price_per_unit), "fees": _n(t.fees),
                "currency": t.currency, "account": t.account.name, "origin": t.origin,
                "estimated": t.origin == "SNAPSHOT",
            }
            for t in txs.filter(status=CONFIRMED).exclude(origin__in=("OPENING", "SNAPSHOT")).order_by("executed_at", "id")
        ]  # fmt: skip
        tickers = _unambiguous_tickers(instrument)
        for row, event in covered_pdf_trades(user):
            if str(event.get("ticker") or "").upper() not in tickers:
                continue
            trades.append(
                {
                    "id": f"P{row.id}",
                    "date": event["trade_date"],
                    "side": event["operation"],
                    "quantity": _n(event["quantity"]),
                    "price": _n(event["price"]),
                    "fees": _n(event["fees"]),
                    "currency": event["currency"],
                    "account": row.batch.account.name,
                    "origin": "PDF_COVERED",
                    "estimated": False,
                    "historical": True,
                    "time_inferred": event.get("time_inferred", False),
                }
            )
        trades.sort(key=lambda item: (item["date"], item["id"]))
        cash = CashEvent.objects.filter(
            account__owner=user, instrument=instrument, kind__in=("DIVIDEND", "WITHHOLDING")
        ).select_related("account")
        dividends = [
            {
                "id": f"C{e.id}", "date": _day(e.occurred_at), "kind": e.kind, "amount": _n(e.amount),
                "currency": e.currency, "account": e.account.name,
            }
            for e in cash.filter(status=CONFIRMED).order_by("occurred_at", "id")
        ]  # fmt: skip
        splits_qs = StockSplit.objects.filter(account__owner=user, instrument=instrument).select_related(
            "account"
        )
        splits = [
            {"id": f"S{s.id}", "date": _day(s.effective_at), "ratio": _n(s.ratio), "account": s.account.name}
            for s in splits_qs.filter(status=CONFIRMED).order_by("effective_at", "id")
        ]
        theses = [
            {"id": t.id, "date": _day(t.created_at), "title": t.title, "price": _n(t.price)}
            for t in InvestmentThesis.objects.filter(user=user, instrument=instrument).order_by(
                "created_at", "id"
            )
        ]
        reversed_count = (
            txs.exclude(status=CONFIRMED).count()
            + cash.exclude(status=CONFIRMED).count()
            + splits_qs.exclude(status=CONFIRMED).count()
        )
        return Response(
            {
                "instrument_id": instrument.id,
                "currency": instrument.currency,
                "trades": trades,
                "dividends": dividends,
                "splits": splits,
                "theses": theses,
                "position": _position(user, instrument),
                "fair_value": _fair_value(user, instrument),
                "reversed_excluded": reversed_count,
                "note": "Posiciones GBM del último reporte; operaciones documentadas del libro y los PDF. "
                "Los saldos de apertura y movimientos estimados no se presentan como compras o ventas reales.",
            }
        )
