from django.conf import settings
from django.db import models


class ProviderQuota(models.Model):
    """Contador compartido por procesos, sin almacenar claves ni consultas."""

    provider = models.CharField(max_length=40)
    minute = models.BigIntegerField()
    used = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["provider", "minute"], name="unique_provider_quota_minute")
        ]


class SecondFactor(models.Model):
    """Código de una app de autenticación. Solo cuenta desde que se confirma (`confirmed_at`)."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="second_factor"
    )
    secret = models.CharField(max_length=255)  # cifrado, ver second_factor.py
    confirmed_at = models.DateTimeField(null=True, blank=True)
    last_step = models.BigIntegerField(default=0)  # último intervalo usado: un código no vale dos veces
    failures = models.PositiveSmallIntegerField(default=0)
    locked_until = models.DateTimeField(null=True, blank=True)


class RecoveryCode(models.Model):
    """Se borra al usarse."""

    factor = models.ForeignKey(SecondFactor, on_delete=models.CASCADE, related_name="recovery_codes")
    digest = models.CharField(max_length=64)


class ServerPreference(models.Model):
    """Ajuste no secreto cambiado desde la pantalla; manda sobre la variable de entorno (ver preferences.py)."""

    name = models.CharField(max_length=40, unique=True)
    value = models.CharField(max_length=100)
    updated_at = models.DateTimeField(auto_now=True)
