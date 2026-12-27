from django.conf import settings
from django.db import models

from modules.instruments.models import Instrument


class TaxClass(models.Model):
    """Regla que el usuario eligió para una emisora en las cifras fiscales de referencia. Inmutable: vale la más reciente."""

    class Rule(models.TextChoices):
        SHARES = "SHARES", "Como acción"
        OTHER = "OTHER", "Aparte"
        PENDING = "PENDING", "Por confirmar"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="tax_classes")
    instrument = models.ForeignKey(Instrument, on_delete=models.PROTECT, related_name="+")
    rule = models.CharField(max_length=10, choices=Rule.choices)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise models.ProtectedError("La clasificación no se modifica; guarda otra.", {self})
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise models.ProtectedError("La clasificación no se borra; guarda otra.", {self})
