"""Lo que te cobra el broker: comisiones del libro y, si anotas los pesos, el margen al cambiar dólares.

Los estados de cuenta solo traen los dólares que llegaron. Los pesos los escribe el usuario (`ExchangedPesos`) y se
comparan con el FIX de Banxico del día del cambio. El FIX es una referencia: nadie está obligado a venderte a ese
precio, así que la diferencia es el costo de cambiar, no un cobro indebido.
"""

from collections import defaultdict
from datetime import datetime, time
from decimal import Decimal

from django.http import Http404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from .fiscal import CENT, MX, ZERO, FixRates
from .models import CashEvent, ExchangedPesos, Transaction

MAX_DAYS = 31  # entre el cambio y el día en que el broker registra los dólares
MAX_GAP = Decimal("0.15")  # más lejos del FIX que esto es un error al teclear, no un margen


def _q(value, places=CENT):
    return None if value is None else str(value.quantize(places))


def _pct(part, whole):
    return part / whole * 100 if whole else None


def commissions(user) -> dict:
    """{moneda: {count, traded, fees, pct, estimated, years}}. Lo estimado no trae comisión: se cuenta aparte."""
    years, estimated = defaultdict(lambda: defaultdict(lambda: [0, ZERO, ZERO])), defaultdict(int)
    rows = Transaction.objects.filter(account__owner=user, status=Transaction.Status.CONFIRMED)
    for t in rows.exclude(origin=Transaction.Origin.OPENING):
        if t.origin == Transaction.Origin.SNAPSHOT:
            estimated[t.currency] += 1
            continue
        year = years[t.currency][t.executed_at.astimezone(MX).year]
        year[0] += 1
        year[1] += t.quantity * t.price_per_unit
        year[2] += t.fees

    def line(count, traded, fees):
        return {"count": count, "traded": _q(traded), "fees": _q(fees), "pct": _q(_pct(fees, traded))}

    return {
        currency: line(*(sum(column) for column in zip(*found.values(), strict=True)))
        | {
            "estimated": estimated[currency],
            "years": [{"year": y} | line(*found[y]) for y in sorted(found, reverse=True)],
        }
        for currency, found in years.items()
    }


def fee_rates(user) -> dict:
    """{moneda: (año, comisión como fracción)} del año más reciente con operaciones documentadas."""
    out = {}
    for currency, found in commissions(user).items():
        year = found["years"][0]
        traded = Decimal(year["traded"])
        out[currency] = (year["year"], Decimal(year["fees"]) / traded if traded else ZERO)
    return out


def _dollars(user):
    return CashEvent.objects.filter(
        account__owner=user,
        status=Transaction.Status.CONFIRMED,
        currency="USD",
        kind__in=(CashEvent.Kind.DEPOSIT, CashEvent.Kind.WITHDRAWAL),
    )


def _fix(rates, event, day):
    """FIX del día del cambio; sin esa fecha, el del día en que el broker registró los dólares."""
    return rates.find("USD", datetime.combine(day, time(12), MX) if day else event.occurred_at)


def exchange(user) -> dict:
    """Movimientos en dólares que se pueden comparar y el costo de los que ya tienen sus pesos."""
    rates, rows, pending = FixRates(), [], []
    count, cost, reference = 0, ZERO, ZERO
    for e in _dollars(user).select_related("exchanged").order_by("-occurred_at", "-id"):
        base = {
            "id": e.id,
            "kind": e.kind,
            "date": e.occurred_at.astimezone(MX).date(),
            "amount": _q(e.amount),
        }
        noted = getattr(e, "exchanged", None)
        if noted is None:
            pending.append(base)
            continue
        fix_day, fix = _fix(rates, e, noted.exchanged_on) or (None, None)
        paid = pct = None
        if fix:
            at_fix = e.amount * fix
            # En un depósito pagas de más; en un retiro recibes de menos.
            paid = noted.pesos - at_fix if e.kind == CashEvent.Kind.DEPOSIT else at_fix - noted.pesos
            pct = paid / at_fix * 100
            count, cost, reference = count + 1, cost + paid, reference + at_fix
        rows.append(
            base
            | {
                "exchanged_on": noted.exchanged_on,
                "pesos": _q(noted.pesos),
                "rate": _q(noted.pesos / e.amount, Decimal("0.0001")),
                "fix": _q(fix, Decimal("0.0001")),
                "fix_date": fix_day,
                "cost": _q(paid),
                "cost_pct": _q(pct),
            }
        )
    summary = {"count": count, "cost": _q(cost), "pct": _q(_pct(cost, reference))} if count else None
    return {"rows": rows, "pending": pending, "summary": summary}


class PesosSerializer(serializers.Serializer):
    pesos = serializers.DecimalField(max_digits=16, decimal_places=2, min_value=CENT)
    exchanged_on = serializers.DateField(required=False, allow_null=True)

    def validate_exchanged_on(self, day):
        if day and day > timezone.now().astimezone(MX).date():
            raise serializers.ValidationError("La fecha del cambio no puede ser futura.")
        return day


class BrokerCostsView(APIView):
    def get(self, request):
        return Response({"commissions": commissions(request.user), "exchange": exchange(request.user)})


class ExchangedPesosView(APIView):
    """Anota, corrige o quita los pesos de un depósito o retiro. No toca el movimiento del libro."""

    def _event(self, request, event):
        found = _dollars(request.user).filter(pk=event).first()
        if found is None:
            raise Http404
        return found

    def put(self, request, event):
        found = self._event(request, event)
        ser = PesosSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        pesos, day = ser.validated_data["pesos"], ser.validated_data.get("exchanged_on")
        if day and abs((day - found.occurred_at.astimezone(MX).date()).days) > MAX_DAYS:
            raise serializers.ValidationError(
                {"exchanged_on": f"La fecha del cambio está a más de {MAX_DAYS} días de este movimiento."}
            )
        fix = _fix(FixRates(), found, day)
        rate = pesos / found.amount
        if fix and abs(rate / fix[1] - 1) > MAX_GAP:
            raise serializers.ValidationError(
                {
                    "pesos": f"Con esos pesos el dólar sale a {rate:.4f} y el FIX era {fix[1]:.4f}. "
                    "Revisa el importe y la fecha."
                }
            )
        ExchangedPesos.objects.update_or_create(event=found, defaults={"pesos": pesos, "exchanged_on": day})
        return Response(exchange(request.user))

    def delete(self, request, event):
        ExchangedPesos.objects.filter(event=self._event(request, event)).delete()
        return Response(exchange(request.user))
