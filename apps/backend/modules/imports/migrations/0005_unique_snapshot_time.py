from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("imports", "0004_importrow_cash_covered")]

    operations = [
        migrations.AddConstraint(
            model_name="positionsnapshot",
            constraint=models.UniqueConstraint(
                fields=("account", "as_of"), name="uniq_snapshot_time_per_account"
            ),
        ),
    ]
