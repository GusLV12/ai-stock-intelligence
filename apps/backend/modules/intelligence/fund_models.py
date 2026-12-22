from django.conf import settings
from django.db import models


class FundComposition(models.Model):
    """Composición de un fondo tomada del archivo que publica su emisora y que sube el usuario. Cada carga se
    conserva; para calcular se usa la de fecha más reciente."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="fund_compositions"
    )
    instrument = models.ForeignKey(
        "instruments.Instrument", on_delete=models.PROTECT, related_name="compositions"
    )
    as_of = models.DateField()  # fecha de los datos según la emisora, no la de la carga
    filename = models.CharField(max_length=255)
    file_sha256 = models.CharField(max_length=64)
    rows = models.JSONField()  # [{"ticker": "AAA", "name": "…", "weight": "0.0712"}], peso sobre el fondo
    total_weight = models.DecimalField(max_digits=9, decimal_places=6)  # suma de lo que trae el archivo
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-as_of", "-id"]

    def delete(self, *args, **kwargs):
        raise models.ProtectedError("Las composiciones se conservan; carga una más reciente.", {self})
