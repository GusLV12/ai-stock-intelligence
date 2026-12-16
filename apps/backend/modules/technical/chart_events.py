"""Lo tuyo sobre el gráfico de una emisora: operaciones, dividendos, splits, costo promedio, Fair Value y tesis.

Solo lectura y siempre del usuario de la sesión. Nada se recalcula aquí: cada dato sale tal cual del libro contable,
de la última valuación guardada o del diario de tesis, con su fecha y su origen.
"""

from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from modules.accounts.models import InvestmentAccount
from modules.instruments.models import Instrument
from modules.intelligence.thesis_models import InvestmentThesis
from modules.portfolio.models import CashEvent, StockSplit, TaxLot, Transaction
from modules.portfolio.services import get_position
from modules.valuations.models import Valuation

# Mismo día que muestran Movimientos y Ventas. Las operaciones reales del libro se guardan a mediodía o al cierre de
# Nueva York, así que caen en su sesión; solo una estimada de un reporte descargado de noche podría cambiar de día.
MX = ZoneInfo("America/Mexico_City")
CONFIRMED = Transaction.Status.CONFIRMED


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


def _position(user, instrument):
    """Costo promedio de tus cuentas con la regla del libro contable (get_position: lotes FIFO abiertos, con comisión).

    El libro solo acepta operaciones en la moneda de la emisora, así que el costo está en esa moneda.
    """
    account_ids = sorted(
        set(
            TaxLot.objects.filter(
                account__owner=user, instrument=instrument, quantity_remaining__gt=0
            ).values_list("account_id", flat=True)
        )
    )
    if not account_ids:
        return None
    quantity = cost = Decimal(0)
    for account in InvestmentAccount.objects.filter(id__in=account_ids):
        pos = get_position(account, instrument)
        quantity += pos.quantity
        cost += pos.cost_basis
    return {
        "quantity": _n(quantity),
        "average_cost": _n((cost / quantity).quantize(Decimal("0.0001"))),
        "currency": instrument.currency,
        "accounts": len(account_ids),
        "source": "Libro contable: lotes abiertos con comisión incluida, como en Portafolio con el libro contable.",
    }


def _fair_value(user, instrument):
    """La valuación más reciente que guardaste para esta emisora, tal como se calculó."""
    saved = Valuation.objects.filter(user=user, instrument=instrument).order_by("-created_at", "-id")
    latest = saved.first()
    if latest is None:
        return None
    out = latest.output or {}
    value_range = out.get("valuation_range") or {}
    return {
        "id": latest.id,
        "label": latest.label,
        "model_version": latest.model_version,
        "created_at": latest.created_at,
        "evaluable": bool(out.get("evaluable")),
        "currency": out.get("currency"),
        "central_value": _n(out.get("central_value")),
        "low": _n(value_range.get("low")),
        "high": _n(value_range.get("high")),
        "market_price": _n(out.get("market_price")),
        "saved": saved.count(),
    }


class ChartEventsView(APIView):
    def get(self, request):
        raw = request.query_params.get("instrument_id", "")
        if not raw.isdigit():
            raise serializers.ValidationError({"instrument_id": "Indica un instrumento."})
        instrument = Instrument.objects.filter(pk=int(raw)).first()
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
            for t in txs.filter(status=CONFIRMED).order_by("executed_at", "id")
        ]  # fmt: skip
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
                "note": "Del libro contable y de tus valuaciones y tesis guardadas; lo revertido no se muestra. "
                "Fechas en hora de Ciudad de México, como en Movimientos.",
            }
        )
