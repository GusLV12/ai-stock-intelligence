"""Ruta para armar el libro desde los estados de cuenta. Sin `confirm=true` solo muestra lo que haría."""

import sqlite3

from rest_framework import serializers
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from modules.accounts.models import InvestmentAccount
from modules.core.requests import as_id
from modules.portfolio.services import LedgerError

from .anchor import statement_history
from .services import ImportError_

MAX_FILES, MAX_FILE, MAX_TOTAL = 80, 5 * 1024 * 1024, 80 * 1024 * 1024


class StatementHistoryView(APIView):
    parser_classes = [MultiPartParser]

    def post(self, request):
        account_id = as_id(request.data.get("account"), "account")
        account = InvestmentAccount.objects.filter(owner=request.user, pk=account_id).first()
        if account is None:
            raise serializers.ValidationError({"account": "Cuenta no encontrada."})
        files = request.FILES.getlist("files")
        if not files or len(files) > MAX_FILES or sum(f.size for f in files) > MAX_TOTAL:
            raise serializers.ValidationError({"files": "Adjunta entre 1 y 80 PDF, hasta 80 MB en total."})
        if any(f.size > MAX_FILE for f in files):
            raise serializers.ValidationError({"files": "Cada PDF debe pesar hasta 5 MB."})
        try:
            result = statement_history(
                account,
                [(f.name, f.read()) for f in files],
                apply=request.data.get("confirm") == "true",
            )
        except (ImportError_, LedgerError) as exc:
            raise serializers.ValidationError({"detail": str(exc)}) from exc
        except (sqlite3.Error, OSError) as exc:  # el respaldo se hace antes de escribir
            raise serializers.ValidationError(
                {"detail": "No se pudo respaldar la base; no se guardó nada."}
            ) from exc
        return Response(result)
