"""Qué regla sigue cada emisora en las cifras fiscales de referencia (plan 14.5.8). La decide el usuario con su contador.

* SHARES: se suma con las ventas de acciones del art. 129 de la LISR, y sus pérdidas se restan de esas ganancias.
* OTHER: va aparte; ni suma ni resta ahí.

Mientras no se marque, las acciones y los ADR se cuentan como acciones, y los fondos y lo demás van aparte. Eso es un
supuesto, no una regla confirmada. Marcar no cambia el libro ni calcula el impuesto."""

from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from modules.instruments.models import Instrument

from .models import Transaction
from .tax_class_models import TaxClass

SHARES, OTHER = TaxClass.Rule.SHARES, TaxClass.Rule.OTHER
CLEAR = (Instrument.AssetClass.STOCK,)  # en lo demás la ley no lo dice con claridad


def default_rule(asset_class: str) -> str:
    return SHARES if asset_class in (Instrument.AssetClass.STOCK, Instrument.AssetClass.ADR) else OTHER


class Rules:
    """La regla vigente de cada emisora de un usuario."""

    def __init__(self, user):
        self.chosen = {}
        for record in TaxClass.objects.filter(user=user):  # de la más reciente a la más antigua
            self.chosen.setdefault(record.instrument_id, record)

    def of(self, instrument_id: int, asset_class: str) -> dict:
        record = self.chosen.get(instrument_id)
        marked = record is not None and record.rule != TaxClass.Rule.PENDING
        return {
            "rule": record.rule if marked else default_rule(asset_class),
            "rule_confirmed": marked,
        }


def tax_classes(user) -> list[dict]:
    """Las emisoras que alguna vez se compraron o vendieron; primero las que la ley no deja claras."""
    rules = Rules(user)
    traded = Transaction.objects.filter(account__owner=user, status=Transaction.Status.CONFIRMED)
    found = Instrument.objects.filter(id__in=traded.values("instrument")).prefetch_related("identifiers")
    rows = [
        {
            "instrument": i.id,
            "ticker": next((x.value for x in i.identifiers.all() if x.kind == "TICKER"), i.name),
            "asset_class": i.asset_class,
            "default": default_rule(i.asset_class),
            "clear": i.asset_class in CLEAR,
            **rules.of(i.id, i.asset_class),
        }
        for i in found
    ]
    return sorted(rows, key=lambda r: (r["clear"], r["asset_class"], r["ticker"]))


class TaxClassesView(APIView):
    def get(self, request):
        return Response({"rows": tax_classes(request.user)})

    def post(self, request):
        body = request.data if isinstance(request.data, dict) else {}
        rule, wanted = body.get("rule"), body.get("instrument")
        if rule not in TaxClass.Rule.values:
            raise serializers.ValidationError({"rule": "Elige «Como acción», «Aparte» o «Por confirmar»."})
        row = next((r for r in tax_classes(request.user) if r["instrument"] == wanted), None)
        if row is None:
            raise serializers.ValidationError({"instrument": "Esa emisora no está en tu libro."})
        now = row["rule"] if row["rule_confirmed"] else TaxClass.Rule.PENDING
        if rule != now:  # elegir lo mismo no añade otra fila
            TaxClass.objects.create(user=request.user, instrument_id=wanted, rule=rule)
        return Response({"rows": tax_classes(request.user)})
