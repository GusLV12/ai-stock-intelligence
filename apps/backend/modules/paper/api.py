from datetime import time
from decimal import Decimal, InvalidOperation

from rest_framework import serializers, status
from rest_framework.exceptions import NotFound
from rest_framework.response import Response
from rest_framework.views import APIView

from modules.instruments.models import InstrumentIdentifier
from modules.quant.models import QuantExperiment
from modules.valuations.fair_value import plain

from . import services as svc
from .engine import PaperError
from .models import PaperAccount, PaperJournalEntry, PaperOrder

MAX_ACCOUNTS = 10
CONFIG_KEYS = {
    "slippage_bps": (0, 500),
    "commission_bps": (0, 500),
    "commission_min": (0, 100),
    "max_position_pct": (0.01, 1),
    "max_price_age_days": (1, 30),
    "max_daily_loss_pct": (0.001, 1),
    "max_open_positions": (1, 100),
    "max_invested_pct": (0.01, 1),
    "max_sector_pct": (0.01, 1),
    "max_trade_loss_pct": (0.001, 1),
}
WHOLE = ("max_price_age_days", "max_open_positions")
DISCLAIMER = (
    "Paper trading: cuenta virtual de práctica. Ninguna ruta de esta sección envía órdenes a un broker ni mueve dinero real; "
    "no es una recomendación de inversión."
)


def _dec(data, key, required=True):
    raw = data.get(key)
    if raw in (None, ""):
        if required:
            raise serializers.ValidationError({key: "Es obligatorio."})
        return None
    try:
        v = Decimal(str(raw))
    except InvalidOperation:
        raise serializers.ValidationError({key: "Número inválido."}) from None
    if not v.is_finite():
        raise serializers.ValidationError({key: "Número inválido."})
    return v


def _rule(data, key):
    """Una regla de la cuenta dentro de su rango; None si viene vacía."""
    value = _dec(data, key, required=False)
    if value is None:
        return None
    lo, hi = CONFIG_KEYS[key]
    if not Decimal(str(lo)) <= value <= Decimal(str(hi)):
        if key in ("max_daily_loss_pct", "max_trade_loss_pct"):  # la pantalla lo pide en porcentaje
            raise serializers.ValidationError({key: "La pérdida máxima debe estar entre 0.1 % y 100 %."})
        if key in ("max_invested_pct", "max_sector_pct", "max_position_pct"):
            raise serializers.ValidationError({key: "El porcentaje debe estar entre 1 % y 100 %."})
        raise serializers.ValidationError({key: f"Debe estar entre {lo} y {hi}."})
    if key in WHOLE:
        if value != value.to_integral_value():
            raise serializers.ValidationError({key: "Debe ser un número entero."})
        return int(value)
    return value


def _hours(data) -> dict:
    """Las dos horas o ninguna, y dentro del mismo día."""
    try:
        start, end = (
            None if data[k] in (None, "") else time.fromisoformat(str(data[k]))
            for k in ("buy_from", "buy_until")
        )
    except ValueError:
        raise serializers.ValidationError({"buy_from": "Escribe la hora como HH:MM."}) from None
    if (start is None) != (end is None):
        raise serializers.ValidationError(
            {"buy_from": "Pon las dos horas del horario o deja las dos vacías."}
        )
    if start is None:
        return {"buy_from": None, "buy_until": None}
    if start.tzinfo or end.tzinfo or start.second or end.second or start.microsecond or end.microsecond:
        raise serializers.ValidationError({"buy_from": "Escribe la hora como HH:MM."})
    if start >= end:
        raise serializers.ValidationError({"buy_from": "La hora de inicio debe ser anterior a la de fin."})
    return {"buy_from": start.isoformat("minutes"), "buy_until": end.isoformat("minutes")}


def _mine(request, pk) -> PaperAccount:
    a = PaperAccount.objects.filter(user=request.user, pk=pk).first()
    if a is None:
        raise NotFound("Cuenta no encontrada.")
    return a


def _order(o: PaperOrder) -> dict:
    ticker = next(
        iter(
            InstrumentIdentifier.objects.filter(instrument_id=o.instrument_id, kind="TICKER").values_list(
                "value", flat=True
            )
        ),
        o.instrument.name,
    )
    return {
        "id": o.id, "ticker": ticker, "instrument": o.instrument_id, "side": o.side, "order_type": o.order_type, "quantity": o.quantity,
        "limit_price": o.limit_price, "stop_price": o.stop_price, "status": o.status, "created_at": o.created_at, "decided_at": o.decided_at,
        "reference_price": o.reference_price, "reference_source": o.reference_source, "fill_price": o.fill_price, "fee": o.fee,
        "adverse_slippage_bps": o.adverse_slippage_bps, "reason": o.reason, "note": o.note, "source": o.source,
    }  # fmt: skip


class AccountsView(APIView):
    def get(self, request):
        out = []
        for a in PaperAccount.objects.filter(user=request.user):
            s = svc.summary(a)
            out.append(
                {
                    "id": a.id,
                    "name": a.name,
                    "currency": a.currency,
                    "initial_cash": a.initial_cash,
                    "equity": s["equity"],
                    "return_pct": s["return_pct"],
                    "valuation_complete": s["valuation_complete"],
                    "created_at": a.created_at,
                }
            )
        return Response(
            plain(
                {
                    "accounts": out,
                    "disclaimer": DISCLAIMER,
                    "defaults": {
                        "slippage_bps": 5,
                        "commission_bps": 0,
                        "max_position_pct": 0.35,
                        "max_price_age_days": 5,
                    },
                }
            )
        )

    def post(self, request):
        data = request.data if isinstance(request.data, dict) else {}
        if PaperAccount.objects.filter(user=request.user).count() >= MAX_ACCOUNTS:
            raise serializers.ValidationError({"detail": f"Máximo {MAX_ACCOUNTS} cuentas."})
        cfg = {}
        for key in CONFIG_KEYS:
            v = _rule(data["config"] if isinstance(data.get("config"), dict) else {}, key)
            if v is not None:
                cfg[key] = v
        try:
            a = svc.create_account(
                request.user, str(data.get("name") or "").strip(), _dec(data, "initial_cash"), cfg
            )
        except PaperError as exc:
            raise serializers.ValidationError({"detail": str(exc)}) from exc
        return Response(plain(svc.summary(a)), status=status.HTTP_201_CREATED)


class AccountView(APIView):
    def get(self, request, pk):
        a = _mine(request, pk)
        return Response(plain({**svc.summary(a), "limits": svc.limits_status(a), "disclaimer": DISCLAIMER}))


class LimitsView(APIView):
    """Pérdida máxima por día y por operación, posiciones a la vez, dinero invertido, por emisora y por sector, y horario
    para comprar. Los porcentajes van en fracción. Un valor vacío quita ese límite; el de emisora vuelve al de fábrica."""

    def put(self, request, pk):
        a = _mine(request, pk)
        data = request.data if isinstance(request.data, dict) else {}
        for key in svc.LIMITS:
            if key not in data:  # quitar un límite tiene que ser a propósito
                raise serializers.ValidationError({key: "Falta este dato."})
        rules = {key: _rule(data, key) for key in svc.LIMITS if key in CONFIG_KEYS}
        a = svc.set_limits(a, rules | _hours(data))
        return Response(plain(svc.limits_status(a)))


class OrdersView(APIView):
    def get(self, request, pk):
        a = _mine(request, pk)
        return Response(plain([_order(o) for o in a.orders.select_related("instrument")[:300]]))

    def post(self, request, pk):
        a = _mine(request, pk)
        data = request.data if isinstance(request.data, dict) else {}
        identifiers = list(
            InstrumentIdentifier.objects.filter(
                kind="TICKER", value__iexact=str(data.get("ticker", "")).strip()
            ).select_related("instrument")
        )
        if not identifiers:
            raise serializers.ValidationError({"ticker": "Emisora no encontrada."})
        if len({i.instrument_id for i in identifiers}) > 1:
            raise serializers.ValidationError(
                {"ticker": "La emisora es ambigua entre mercados; no se puede simular esta orden."}
            )
        ident = identifiers[0]
        try:
            o = svc.place_order(
                a, ident.instrument, str(data.get("side", "")).upper(), _dec(data, "quantity"), str(data.get("order_type", "MARKET")).upper(),
                _dec(data, "limit_price", required=False), note=str(data.get("note", "")), source=_source(request, data),
                stop_price=_dec(data, "stop_price", required=False),
            )  # fmt: skip
        except PaperError as exc:
            raise serializers.ValidationError({"detail": str(exc)}) from exc
        return Response(plain(_order(o)), status=status.HTTP_201_CREATED)


def _source(request, data) -> dict:
    exp = data.get("experiment")
    if exp in (None, ""):
        return {}
    if not isinstance(exp, int) or not QuantExperiment.objects.filter(pk=exp, user=request.user).exists():
        raise serializers.ValidationError({"experiment": "Experimento no encontrado."})
    return {"kind": "quant", "experiment": exp}


class CancelOrderView(APIView):
    def post(self, request, pk, order_id):
        o = (
            PaperOrder.objects.filter(pk=order_id, account=_mine(request, pk))
            .select_related("instrument")
            .first()
        )
        if o is None:
            raise NotFound("Orden no encontrada.")
        try:
            return Response(plain(_order(svc.cancel_order(o))))
        except PaperError as exc:
            raise serializers.ValidationError({"detail": str(exc)}) from exc


class ProcessView(APIView):
    def post(self, request, pk):
        return Response(plain(svc.process_pending(_mine(request, pk))))


class EquityView(APIView):
    def get(self, request, pk):
        a = _mine(request, pk)
        return Response(
            plain(
                {
                    "curve": [{"date": c["date"], "equity": c["equity"]} for c in svc.equity_curve(a)],
                    "metrics": svc.metrics(a),
                }
            )
        )


class JournalView(APIView):
    def get(self, request, pk):
        a = _mine(request, pk)
        return Response(
            plain(
                [
                    {
                        "id": e.id,
                        "kind": e.kind,
                        "text": e.text,
                        "order": e.order_id,
                        "created_at": e.created_at,
                    }
                    for e in a.journal.all()[:200]
                ]
            )
        )

    def post(self, request, pk):
        a = _mine(request, pk)
        data = request.data if isinstance(request.data, dict) else {}
        text = str(data.get("text", "")).strip()
        kind = data.get("kind", "NOTE")
        if not 1 <= len(text) <= 3000:
            raise serializers.ValidationError({"text": "Entre 1 y 3000 caracteres."})
        if kind not in PaperJournalEntry.Kind.values:
            raise serializers.ValidationError(
                {"kind": f"Debe ser uno de {', '.join(PaperJournalEntry.Kind.values)}."}
            )
        order = None
        if data.get("order") not in (None, ""):
            order = PaperOrder.objects.filter(
                pk=data["order"] if isinstance(data["order"], int) else -1, account=a
            ).first()
            if order is None:
                raise serializers.ValidationError({"order": "Orden no encontrada en esta cuenta."})
        e = PaperJournalEntry.objects.create(account=a, order=order, kind=kind, text=text)
        return Response(
            plain(
                {"id": e.id, "kind": e.kind, "text": e.text, "order": e.order_id, "created_at": e.created_at}
            ),
            status=status.HTTP_201_CREATED,
        )


class ProposalView(APIView):
    def get(self, request, pk):
        a = _mine(request, pk)
        try:
            exp_id, top_k = (
                int(request.query_params.get("experiment", "")),
                int(request.query_params.get("top_k", 3)),
            )
        except ValueError:
            raise serializers.ValidationError(
                {"experiment": "Indica el experimento y un top_k numérico."}
            ) from None
        if not 1 <= top_k <= 20:
            raise serializers.ValidationError({"top_k": "Entre 1 y 20."})
        exp = QuantExperiment.objects.filter(pk=exp_id, user=request.user).first()
        if exp is None:
            raise NotFound("Experimento no encontrado.")
        return Response(plain(svc.propose_from_experiment(a, exp, top_k)))
