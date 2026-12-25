from django.conf import settings
from django.db import models


class InvestmentGoal(models.Model):
    """Cuánto quiere juntar el usuario, para cuándo y con qué aportación. Es una preferencia: guardar otra la reemplaza."""

    class Currency(models.TextChoices):
        MXN = "MXN", "Pesos"
        USD = "USD", "Dólares"

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="investment_goal"
    )
    amount = models.DecimalField(max_digits=16, decimal_places=2)
    currency = models.CharField(max_length=3, choices=Currency.choices, default=Currency.MXN)
    target_month = models.DateField()  # primer día del mes en que quiere tenerlo
    monthly = models.DecimalField(max_digits=16, decimal_places=2)
    # Supuestos de rendimiento anual y de inflación, en porcentaje: los pone el usuario.
    low_pct = models.DecimalField(max_digits=6, decimal_places=2)
    mid_pct = models.DecimalField(max_digits=6, decimal_places=2)
    high_pct = models.DecimalField(max_digits=6, decimal_places=2)
    inflation_pct = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)
