from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("intelligence", "0005_meta_de_inversion")]

    operations = [
        migrations.AddField(
            model_name="portfoliopolicy",
            name="max_industry_pct",
            field=models.DecimalField(blank=True, decimal_places=2, max_digits=6, null=True),
        ),
    ]
