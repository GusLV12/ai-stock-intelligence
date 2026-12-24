from django.db import migrations

# Copia fija de `known.py`: una migración no debe cambiar si la lista crece.
BANKS = ["BAC", "GS", "JPM", "MS", "NU", "WFC"]


def mark_banks(apps, schema_editor):
    Instrument = apps.get_model("instruments", "Instrument")
    ids = Instrument.objects.filter(
        asset_class="STOCK", currency="USD", sector_kind="non_financial",
        identifiers__kind="TICKER", identifiers__value__in=BANKS,
    ).values_list("id", flat=True)  # fmt: skip
    Instrument.objects.filter(id__in=list(ids)).update(sector_kind="bank")


class Migration(migrations.Migration):
    dependencies = [("instruments", "0005_vwo_es_un_fondo")]
    operations = [migrations.RunPython(mark_banks, migrations.RunPython.noop)]
