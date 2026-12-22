"""Segundo factor opcional: código de 6 dígitos (TOTP, RFC 6238) de una app de autenticación.

* El secreto se guarda cifrado con una clave derivada de `SECRET_KEY`. Si esa clave cambia, los códigos dejan de valer:
  se entra con un código de recuperación o se desactiva con `manage.py disable_second_factor`.
* Cada código sirve una sola vez, y varios fallos seguidos bloquean el segundo factor un rato aunque cambie la IP.
* De los códigos de recuperación solo se guarda su hash; se muestran una vez.
"""

import base64
import hashlib
import secrets
import time
from datetime import timedelta

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import constant_time
from cryptography.hazmat.primitives.hashes import SHA1
from cryptography.hazmat.primitives.twofactor.totp import TOTP
from django.conf import settings
from django.db.models import F
from django.utils import timezone

from .models import RecoveryCode, SecondFactor

STEP = 30
ISSUER = "AI Stock Intelligence"
MAX_FAILURES = 5
LOCK = timedelta(minutes=15)
RECOVERY_CODES = 8


class SecondFactorError(Exception):
    """Mensaje apto para mostrarse a quien ya acertó la contraseña."""


def _fernet() -> Fernet:
    digest = hashlib.sha256(b"second-factor:" + settings.SECRET_KEY.encode()).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def _totp(secret: bytes) -> TOTP:
    # SHA1 es lo que esperan las apps de autenticación; en HMAC sigue siendo adecuado.
    return TOTP(secret, 6, SHA1(), STEP)  # nosec B303


def _digest(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


def _clean(code: str) -> str:
    return "".join(c for c in str(code)[:64] if c.isalnum()).upper()


def enabled_factor(user) -> SecondFactor | None:
    return SecondFactor.objects.filter(user=user, confirmed_at__isnull=False).first()


def start(user) -> dict:
    """Crea un secreto pendiente. No exige nada al entrar hasta que se confirma con un código."""
    if enabled_factor(user):
        raise SecondFactorError("El segundo factor ya está activado.")
    secret = secrets.token_bytes(20)
    SecondFactor.objects.update_or_create(
        user=user,
        defaults={
            "secret": _fernet().encrypt(secret).decode(),
            "last_step": 0,
            "failures": 0,
            "locked_until": None,
        },
    )
    return {
        "secret": base64.b32encode(secret).decode(),
        "uri": _totp(secret).get_provisioning_uri(user.get_username(), ISSUER),
    }


def _matching_step(factor: SecondFactor, code: str) -> int | None:
    try:
        secret = _fernet().decrypt(factor.secret.encode())
    except InvalidToken:
        return None
    totp, now = _totp(secret), int(time.time()) // STEP
    for step in (now, now - 1, now + 1):  # tolera medio minuto de diferencia entre relojes
        if constant_time.bytes_eq(totp.generate(step * STEP), code.encode()):
            return step
    return None


def _use(factor: SecondFactor, code: str) -> bool:
    """Gasta el código si es válido. Las escrituras condicionadas evitan que dos peticiones usen el mismo."""
    if len(code) == 6 and code.isascii() and code.isdigit():
        step = _matching_step(factor, code)
        return step is not None and bool(
            SecondFactor.objects.filter(pk=factor.pk, last_step__lt=step).update(last_step=step)
        )
    return bool(RecoveryCode.objects.filter(factor=factor, digest=_digest(code)).delete()[0])


def verify(factor: SecondFactor, code: str) -> None:
    if factor.locked_until and factor.locked_until > timezone.now():
        raise SecondFactorError("Demasiados códigos incorrectos. Espera 15 minutos.")
    row = SecondFactor.objects.filter(pk=factor.pk)
    if _use(factor, _clean(code)):
        row.update(failures=0, locked_until=None)
        return
    row.update(failures=F("failures") + 1)
    if row.filter(failures__gte=MAX_FAILURES).update(failures=0, locked_until=timezone.now() + LOCK):
        raise SecondFactorError("Demasiados códigos incorrectos. Espera 15 minutos.")
    raise SecondFactorError("El código no es correcto o ya se usó.")


def confirm(user, code: str) -> list[str]:
    """Activa el segundo factor y devuelve los códigos de recuperación (única vez que se ven)."""
    factor = SecondFactor.objects.filter(user=user, confirmed_at__isnull=True).first()
    if factor is None:
        raise SecondFactorError("Primero genera una clave para tu app de autenticación.")
    verify(factor, code)
    codes = [base64.b32encode(secrets.token_bytes(10)).decode() for _ in range(RECOVERY_CODES)]
    RecoveryCode.objects.filter(factor=factor).delete()
    RecoveryCode.objects.bulk_create(RecoveryCode(factor=factor, digest=_digest(c)) for c in codes)
    SecondFactor.objects.filter(pk=factor.pk).update(confirmed_at=timezone.now())
    return ["-".join(c[i : i + 4] for i in range(0, 16, 4)) for c in codes]


def disable(user) -> bool:
    return bool(SecondFactor.objects.filter(user=user).delete()[0])
