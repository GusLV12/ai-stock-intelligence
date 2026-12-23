"""Efectivo del libro contra los estados de cuenta: ver la comparación y añadir estados."""

from rest_framework import serializers
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from modules.accounts.models import InvestmentAccount
from modules.core.requests import as_id

from .services import ImportError_
from .statement_cash import compare_cash, save_statements

MAX_FILES, MAX_FILE, MAX_TOTAL = 80, 5 * 1024 * 1024, 80 * 1024 * 1024


def _account(request, value):
    account = InvestmentAccount.objects.filter(owner=request.user, pk=as_id(value, "account")).first()
    if account is None:
        raise serializers.ValidationError({"account": "Cuenta no encontrada."})
    return account


class StatementCashView(APIView):
    parser_classes = [MultiPartParser]

    def get(self, request):
        return Response(compare_cash(_account(request, request.query_params.get("account"))))

    def post(self, request):
        account = _account(request, request.data.get("account"))
        files = request.FILES.getlist("files")
        if not files or len(files) > MAX_FILES or sum(f.size for f in files) > MAX_TOTAL:
            raise serializers.ValidationError({"files": "Adjunta entre 1 y 80 PDF, hasta 80 MB en total."})
        if any(f.size > MAX_FILE for f in files):
            raise serializers.ValidationError({"files": "Cada PDF debe pesar hasta 5 MB."})
        try:
            documents = save_statements(account, [(f.name, f.read()) for f in files])
        except ImportError_ as exc:
            raise serializers.ValidationError({"detail": str(exc)}) from exc
        return Response({**compare_cash(account), "documents": documents})
