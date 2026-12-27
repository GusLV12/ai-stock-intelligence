from decimal import Decimal

from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from modules.portfolio.broker_costs import fee_rates
from modules.valuations.fair_value import plain

from .api import _policy_dict
from .contribution import MODES, ContributionError, spread
from .holdings import BASE_CURRENCY, load_holdings
from .models import active_policy


class _Plan(serializers.Serializer):
    amount = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=Decimal("0.01"))
    currency = serializers.ChoiceField(choices=("USD", "MXN"))
    mode = serializers.ChoiceField(choices=MODES)
    tickers = serializers.ListField(
        child=serializers.CharField(max_length=20), max_length=100, required=False, default=list
    )


class ContributionPreviewView(APIView):
    """Reparte una aportación hipotética entre lo que se tiene. No guarda ni registra nada."""

    def post(self, request):
        form = _Plan(data=request.data)
        form.is_valid(raise_exception=True)
        plan = form.validated_data
        loaded = load_holdings(request.user)
        amount = plan["amount"]
        if plan["currency"] == "MXN":
            if loaded["fx"] is None:
                raise serializers.ValidationError(
                    {"detail": "No hay un tipo de cambio guardado: escribe la aportación en USD."}
                )
            amount /= loaded["fx"]["rate"]
        year, rate = fee_rates(request.user).get(BASE_CURRENCY, (None, Decimal(0)))
        policy = active_policy(request.user)
        try:
            result = spread(
                loaded["holdings"],
                amount,
                plan["mode"],
                rate,
                plan["tickers"],
                policy and _policy_dict(policy),
            )
        except ContributionError as exc:
            raise serializers.ValidationError({"detail": str(exc)}) from exc
        result |= {"amount": plan["amount"], "currency": plan["currency"]}
        result |= {"fee_pct": rate * 100, "fee_year": year}
        return Response(plain(result | {"fx": loaded["fx"], "provenance": loaded["provenance"]}))
