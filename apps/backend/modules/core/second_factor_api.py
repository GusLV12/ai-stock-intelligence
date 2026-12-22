"""Activar y desactivar el segundo factor desde Ajustes. Cada cambio pide la contraseña o un código, con límite propio."""

from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from . import second_factor
from .settings_api import SensitiveThrottle

NO_STORE = {"Cache-Control": "no-store"}


class _Password(serializers.Serializer):
    password = serializers.CharField(max_length=200, trim_whitespace=False)


class _Code(serializers.Serializer):
    code = serializers.CharField(max_length=64)


class _PasswordAndCode(_Password, _Code):
    pass


class _SecondFactorView(APIView):
    throttle_classes = [SensitiveThrottle]
    serializer = _Password

    def post(self, request):
        data = self.serializer(data=request.data)
        data.is_valid(raise_exception=True)
        data = data.validated_data
        if "password" in data and not request.user.check_password(data["password"]):
            raise serializers.ValidationError({"password": "La contraseña no es correcta."})
        try:
            return Response(self.act(request.user, data), headers=NO_STORE)
        except second_factor.SecondFactorError as exc:
            raise serializers.ValidationError({"detail": str(exc)}) from None


class StartSecondFactorView(_SecondFactorView):
    def act(self, user, data):
        return second_factor.start(user)


class ConfirmSecondFactorView(_SecondFactorView):
    serializer = _Code

    def act(self, user, data):
        return {"recovery_codes": second_factor.confirm(user, data["code"])}


class DisableSecondFactorView(_SecondFactorView):
    serializer = _PasswordAndCode

    def act(self, user, data):
        factor = second_factor.enabled_factor(user)
        if factor is None:
            raise second_factor.SecondFactorError("El segundo factor no está activado.")
        second_factor.verify(factor, data["code"])
        second_factor.disable(user)
        return {"enabled": False}
