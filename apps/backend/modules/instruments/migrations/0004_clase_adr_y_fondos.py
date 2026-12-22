from django.db import migrations

# Copia fija de `known.py`: una migración no debe cambiar si la lista crece.
CLASSES = {"ADR": ["SAP", "SONY", "TSM"], "ETF": ["GLDM", "PSLV", "VOO"]}


def classify(apps, schema_editor):
    Instrument = apps.get_model("instruments", "Instrument")
    for asset_class, tickers in CLASSES.items():
        ids = Instrument.objects.filter(
            asset_class="STOCK", currency="USD", identifiers__kind="TICKER", identifiers__value__in=tickers
        ).values_list("id", flat=True)
        Instrument.objects.filter(id__in=list(ids)).update(asset_class=asset_class)


class Migration(migrations.Migration):
    dependencies = [("instruments", "0003_instrument_research_only")]
    operations = [migrations.RunPython(classify, migrations.RunPython.noop)]
