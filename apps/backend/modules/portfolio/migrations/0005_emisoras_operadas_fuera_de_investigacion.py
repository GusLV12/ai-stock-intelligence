"""Las emisoras ya operadas o reportadas por GBM dejan de estar ocultas como «solo investigación»."""

from django.db import migrations


def unhide(apps, schema_editor):
    Instrument = apps.get_model("instruments", "Instrument")
    Identifier = apps.get_model("instruments", "InstrumentIdentifier")
    Transaction = apps.get_model("portfolio", "Transaction")
    SnapshotLine = apps.get_model("imports", "SnapshotLine")
    traded = set(Transaction.objects.values_list("instrument_id", flat=True))
    reported = SnapshotLine.objects.values_list("ticker", flat=True)
    traded |= set(
        Identifier.objects.filter(kind="TICKER", value__in=reported).values_list("instrument_id", flat=True)
    )
    Instrument.objects.filter(pk__in=traded, research_only=True).update(research_only=False)


class Migration(migrations.Migration):
    dependencies = [
        ("portfolio", "0004_split"),
        ("instruments", "0003_instrument_research_only"),
        ("imports", "0007_positionsnapshot_omitted"),
    ]
    operations = [migrations.RunPython(unhide, migrations.RunPython.noop)]
