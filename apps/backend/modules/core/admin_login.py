"""El panel /admin comparte la sesión con la app: quien usa segundo factor entra por la app, que es donde se pide el código."""

from django.contrib.admin.forms import AdminAuthenticationForm
from django.core.exceptions import ValidationError

from .second_factor import enabled_factor


class AdminLoginForm(AdminAuthenticationForm):
    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)
        if enabled_factor(user):
            raise ValidationError(
                "Tu cuenta usa segundo factor: inicia sesión en la app y vuelve a abrir este panel."
            )
