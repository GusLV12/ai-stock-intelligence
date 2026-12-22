"""Claves MCP desde Ajustes. La clave en claro solo viaja en la respuesta que la crea; después solo queda su hash."""

from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import NotFound
from rest_framework.response import Response
from rest_framework.views import APIView

from modules.accounts.models import InvestmentAccount
from modules.core.settings_api import SensitiveThrottle

from .models import McpAuditLog, McpCredential
from .services import SCOPES, create_credential, revoke

RECENT_CALLS = 20


def _state(cred) -> str:
    if cred.revoked_at:
        return "revoked"
    return "active" if cred.expires_at > timezone.now() else "expired"


def _row(cred) -> dict:
    return {
        "id": cred.id,
        "name": cred.name,
        "prefix": cred.prefix,
        "oauth": bool(cred.oauth_issuer),
        "scopes": cred.scopes,
        "accounts": [a.name for a in cred.accounts.all()],
        "state": _state(cred),
        "created_at": cred.created_at,
        "expires_at": cred.expires_at,
        "last_used_at": cred.last_used_at,
    }


class NewCredential(serializers.Serializer):
    name = serializers.CharField(max_length=100)
    scopes = serializers.ListField(child=serializers.ChoiceField(choices=list(SCOPES)), allow_empty=False)
    accounts = serializers.ListField(child=serializers.IntegerField(), allow_empty=False, max_length=100)
    days = serializers.IntegerField(min_value=1, max_value=365)
    password = serializers.CharField(max_length=200, trim_whitespace=False)


class McpKeysView(APIView):
    def get_throttles(self):
        return [SensitiveThrottle()] if self.request.method == "POST" else []

    def get(self, request):
        creds = McpCredential.objects.filter(owner=request.user).prefetch_related("accounts").order_by("-id")
        calls = McpAuditLog.objects.filter(owner=request.user).select_related("credential")[:RECENT_CALLS]
        return Response(
            {
                "scopes": [{"id": k, "label": v} for k, v in SCOPES.items()],
                "keys": [_row(c) for c in creds],
                "recent": [
                    {
                        "id": c.id,
                        "tool": c.tool,
                        "status": c.get_status_display(),
                        "key": c.credential.name if c.credential else c.credential_prefix,
                        "at": c.created_at,
                    }
                    for c in calls
                ],
            }
        )

    def post(self, request):
        data = NewCredential(data=request.data)
        data.is_valid(raise_exception=True)
        data = data.validated_data
        if not request.user.check_password(data["password"]):
            raise serializers.ValidationError({"password": "La contraseña no es correcta."})
        wanted = set(data["accounts"])
        accounts = list(InvestmentAccount.objects.filter(owner=request.user, id__in=wanted))
        if len(accounts) != len(wanted):
            raise serializers.ValidationError({"accounts": "Cuenta no encontrada."})
        try:
            cred, key = create_credential(request.user, data["name"], data["scopes"], accounts, data["days"])
        except ValueError as exc:
            raise serializers.ValidationError({"detail": str(exc)}) from None
        return Response({**_row(cred), "key": key}, status=201, headers={"Cache-Control": "no-store"})


class RevokeMcpKeyView(APIView):
    def post(self, request, pk):
        cred = McpCredential.objects.filter(owner=request.user, pk=pk).first()
        if cred is None:
            raise NotFound("Clave no encontrada.")
        revoke(cred)
        return Response(_row(cred))
