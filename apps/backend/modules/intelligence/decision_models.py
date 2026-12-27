from django.conf import settings
from django.db import models

from modules.instruments.models import Instrument


class DecisionNote(models.Model):
    """Qué concluyó el usuario de una emisora, con el precio de ese día (plan 12.3). Inmutable: cambiar de opinión es
    guardar otra. No es una orden ni una recomendación."""

    class Conclusion(models.TextChoices):
        WATCH = "WATCH", "Observar"
        RESEARCH = "RESEARCH", "Investigar"
        SIMULATE = "SIMULATE", "Simular"
        DISCARD = "DISCARD", "Descartar"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="decision_notes"
    )
    instrument = models.ForeignKey(Instrument, on_delete=models.PROTECT, related_name="+")
    conclusion = models.CharField(max_length=10, choices=Conclusion.choices)
    note = models.TextField(max_length=1000)
    review_on = models.DateField(null=True, blank=True)
    price = models.DecimalField(max_digits=38, decimal_places=10, null=True, blank=True)
    price_source = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def delete(self, *args, **kwargs):
        raise models.ProtectedError("Las conclusiones no se borran; guarda otra.", {self})
