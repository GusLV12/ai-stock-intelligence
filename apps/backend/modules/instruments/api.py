from django.db import transaction
from rest_framework import mixins, serializers, viewsets

from .models import Instrument, InstrumentIdentifier


class IdentifierSerializer(serializers.ModelSerializer):
    class Meta:
        model = InstrumentIdentifier
        fields = ["kind", "value"]


class InstrumentSerializer(serializers.ModelSerializer):
    identifiers = IdentifierSerializer(many=True, required=False)

    class Meta:
        model = Instrument
        fields = [
            "id",
            "asset_class",
            "name",
            "market",
            "currency",
            "quantity_scale",
            "sector_kind",
            "identifiers",
        ]
        read_only_fields = ["id"]

    def validate_quantity_scale(self, value):
        if value > 18:
            raise serializers.ValidationError("Máximo 18 decimales.")
        return value

    def validate(self, attrs):
        """Un mismo símbolo puede existir en otro mercado, pero no dos veces en el mismo."""
        seen = set()
        for ident in attrs.get("identifiers", []):
            key = (ident["kind"], ident["value"].upper())
            taken = InstrumentIdentifier.objects.filter(
                kind=ident["kind"],
                value__iexact=ident["value"],
                instrument__market__iexact=attrs.get("market", ""),
            )
            if key in seen or taken.exists():
                raise serializers.ValidationError(
                    {"identifiers": f"{ident['value']} ya está registrado en ese mercado."}
                )
            seen.add(key)
        return attrs

    @transaction.atomic
    def create(self, validated_data):
        identifiers = validated_data.pop("identifiers", [])
        instrument = Instrument.objects.create(**validated_data)
        for ident in identifiers:
            InstrumentIdentifier.objects.create(instrument=instrument, **ident)
        return instrument


class InstrumentViewSet(
    mixins.ListModelMixin, mixins.CreateModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet
):
    serializer_class = InstrumentSerializer
    queryset = Instrument.objects.filter(research_only=False).prefetch_related("identifiers").order_by("id")
