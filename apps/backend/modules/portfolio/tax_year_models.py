from django.conf import settings
from django.db import models


class TaxYearRecord(models.Model):
    """El usuario marcó un ejercicio como declarado, o quitó la marca. Guarda las cifras de ese día para poder avisar si
    cambian después. Inmutable: vale la fila más reciente de cada año. No prueba que la declaración se presentó."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="tax_years")
    year = models.PositiveSmallIntegerField()
    declared = models.BooleanField()
    figures = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise models.ProtectedError("El registro de ejercicios no se modifica; guarda otro.", {self})
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise models.ProtectedError("El registro de ejercicios no se borra.", {self})
