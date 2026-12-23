from django.db import migrations


def classify(apps, schema_editor):
    Instrument = apps.get_model("instruments", "Instrument")
    ids = Instrument.objects.filter(
        asset_class="STOCK", currency="USD", identifiers__kind="TICKER", identifiers__value="VWO"
    ).values_list("id", flat=True)
    Instrument.objects.filter(id__in=list(ids)).update(asset_class="ETF")


class Migration(migrations.Migration):
    dependencies = [("instruments", "0004_clase_adr_y_fondos")]
    operations = [migrations.RunPython(classify, migrations.RunPython.noop)]
