import hashlib
import sqlite3
from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.http import HttpResponse
from rest_framework import serializers, status
from rest_framework.exceptions import NotFound
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from modules.accounts.models import InvestmentAccount
from modules.core.requests import as_id

from .backup import backup_database
from .drivewealth import preview_drivewealth
from .drivewealth_ledger import preview_drivewealth_batch
from .exports import export_csv, export_json
from .manual import TYPES as MOVEMENT_TYPES
from .manual import FarPriceError, register_movement, reverse_movement
from .models import DifferenceLink, ImportBatch, PositionSnapshot
from .pending import link_difference, pending_buys, pending_sales
from .services import ImportError_, confirm_import, preview_import
from .snapshots import import_snapshot, reconcile, snapshot_cash
from .sync import apply_snapshot_sync, reconcile_cash, review_plan

MAX_UPLOAD_BYTES = 5 * 1024 * 1024


def _own_account(request, account_id):
    acc = InvestmentAccount.objects.filter(owner=request.user, pk=as_id(account_id, "account")).first()
    if acc is None:
        raise serializers.ValidationError({"account": "Cuenta no encontrada."})
    return acc


def _batch_data(batch: ImportBatch, with_rows=True):
    data = {
        "id": batch.id,
        "account": batch.account_id,
        "filename": batch.filename,
        "status": batch.status,
        "adapter_version": batch.adapter_version,
        "created_at": batch.created_at,
        "confirmed_at": batch.confirmed_at,
        "summary": {},
    }
    rows = list(batch.rows.all())
    for r in rows:
        data["summary"][r.status] = data["summary"].get(r.status, 0) + 1
    if with_rows:
        data["rows"] = [
            {
                "row": r.row_number,
                "ticker": r.raw.get("ticker", ""),
                "status": r.status,
                "errors": r.errors,
                "data": r.normalized or r.raw,
            }
            for r in rows
        ]
    return data


class ImportsView(APIView):
    parser_classes = [MultiPartParser]

    def post(self, request):
        acc = _own_account(request, request.data.get("account"))
        upload = request.FILES.get("file")
        if upload is None:
            raise serializers.ValidationError({"file": "Adjunta un archivo CSV."})
        if upload.size > MAX_UPLOAD_BYTES:
            raise serializers.ValidationError({"file": "El archivo supera 5 MB."})
        try:
            resume = request.data.get("resume_preview") == "true"
            batch = preview_import(acc, upload.read(), upload.name or "", resume_preview=resume)
        except ImportError_ as exc:
            raise serializers.ValidationError({"detail": str(exc)}) from exc
        return Response(_batch_data(batch), status=status.HTTP_201_CREATED)


class ImportDetailView(APIView):
    def get(self, request, pk):
        batch = _get_batch(request, pk)
        return Response(_batch_data(batch))


class ImportConfirmView(APIView):
    def post(self, request, pk):
        batch = _get_batch(request, pk)
        try:
            result = confirm_import(batch)
        except (ImportError_, ValueError) as exc:
            raise serializers.ValidationError({"detail": str(exc)}) from exc
        batch.refresh_from_db()
        return Response({"result": result, "batch": _batch_data(batch, with_rows=False)})


class ExportView(APIView):
    def get(self, request):
        acc = _own_account(request, request.query_params.get("account"))
        fmt = request.query_params.get("format", "csv")
        if fmt == "json":
            return HttpResponse(export_json(acc), content_type="application/json; charset=utf-8")
        if fmt == "csv":
            resp = HttpResponse(export_csv(acc), content_type="text/csv; charset=utf-8")
            resp["Content-Disposition"] = 'attachment; filename="movimientos.csv"'
            return resp
        raise serializers.ValidationError({"format": "Usa csv o json."})


def _get_batch(request, pk):
    batch = ImportBatch.objects.filter(pk=pk, account__owner=request.user).first()
    if batch is None:
        raise NotFound("Lote no encontrado.")
    return batch


def _rec_data(rows):
    return [{k: (str(v) if isinstance(v, Decimal) else v) for k, v in r.items()} for r in rows]


def _snapshot_data(snap: PositionSnapshot, rows):
    summary = {}
    for r in rows:
        summary[r["status"]] = summary.get(r["status"], 0) + 1
    cash, cash_conflict = snapshot_cash(snap)
    return {
        "id": snap.id,
        "account": snap.account_id,
        "as_of": snap.as_of,
        "cash": str(cash) if cash is not None else None,
        "cash_conflict": cash_conflict,
        "opening_applied_at": snap.opening_applied_at,
        "synced_at": snap.synced_at,
        "omitted": snap.omitted,
        "cash_reconciliation": reconcile_cash(snap),
        "summary": summary,
        "reconciliation": _rec_data(rows),
    }


def _get_snapshot(request, pk):
    snap = PositionSnapshot.objects.filter(pk=pk, account__owner=request.user).first()
    if snap is None:
        raise NotFound("Reporte no encontrado.")
    return snap


class PositionsImportView(APIView):
    parser_classes = [MultiPartParser]

    def get(self, request):
        """Último reporte de la cuenta y lo que habría que registrar para que el libro coincida."""
        acc = _own_account(request, request.query_params.get("account"))
        snap = PositionSnapshot.objects.filter(account=acc).order_by("-as_of", "-id").first()
        if snap is None:
            return Response({"snapshot": None})
        return Response({"snapshot": snap.id, "as_of": snap.as_of, **review_plan(snap)})

    def post(self, request):
        acc = _own_account(request, request.data.get("account"))
        upload = request.FILES.get("file")
        if upload is None:
            raise serializers.ValidationError({"file": "Adjunta el XLSX de portafolio."})
        if upload.size > MAX_UPLOAD_BYTES:
            raise serializers.ValidationError({"file": "El archivo supera 5 MB."})
        as_of = None
        if raw := request.data.get("as_of"):
            try:
                as_of = datetime.fromisoformat(raw)
            except ValueError as exc:
                raise serializers.ValidationError({"as_of": "Fecha ISO 8601 inválida."}) from exc
        try:
            snap = import_snapshot(acc, upload.read(), upload.name or "", as_of)
        except ImportError_ as exc:
            raise serializers.ValidationError({"detail": str(exc)}) from exc
        return Response(_snapshot_data(snap, reconcile(snap)), status=status.HTTP_201_CREATED)


class SnapshotReconciliationView(APIView):
    def get(self, request, pk):
        snap = _get_snapshot(request, pk)
        return Response(_snapshot_data(snap, reconcile(snap)))


class PendingSnapshotSalesView(APIView):
    def get(self, request):
        account = _own_account(request, request.query_params.get("account"))
        if account.broker != InvestmentAccount.Broker.GBM_USA:
            raise serializers.ValidationError({"account": "Selecciona una cuenta GBM Trading USA."})
        return Response({"account": account.id, "pending": pending_sales(account) + pending_buys(account)})


class DifferenceLinksView(APIView):
    def post(self, request):
        account = _own_account(request, request.data.get("account"))
        transaction = as_id(request.data.get("transaction"), "transaction")
        try:
            link = link_difference(account, str(request.data.get("difference", "")), transaction)
        except ImportError_ as exc:
            raise serializers.ValidationError({"detail": str(exc)}) from exc
        return Response({"transaction": link.transaction_id}, status=status.HTTP_201_CREATED)


class DifferenceLinkView(APIView):
    """Quitar el enlace no toca la operación."""

    def delete(self, request, transaction):
        deleted, _ = DifferenceLink.objects.filter(
            transaction_id=transaction, transaction__account__owner=request.user
        ).delete()
        if not deleted:
            raise NotFound("Enlace no encontrado.")
        return Response(status=status.HTTP_204_NO_CONTENT)


class DriveWealthPreviewView(APIView):
    parser_classes = [MultiPartParser]

    def post(self, request):
        account = _own_account(request, request.data.get("account"))
        if account.broker != InvestmentAccount.Broker.GBM_USA:
            raise serializers.ValidationError({"account": "Selecciona una cuenta GBM Trading USA."})
        upload = request.FILES.get("file")
        if upload is None or upload.size > MAX_UPLOAD_BYTES:
            raise serializers.ValidationError({"file": "Adjunta un PDF de hasta 5 MB."})
        try:
            data = preview_drivewealth(upload.read())
        except ImportError_ as exc:
            raise serializers.ValidationError({"detail": str(exc)}) from exc
        pending = pending_sales(account)
        for row in data["rows"]:
            row["candidates"] = [
                item["id"]
                for item in pending
                if row["operation"] == "SELL"
                and row["ticker"] == item["ticker"]
                and item["previous_as_of"].astimezone(ZoneInfo("America/Mexico_City")).date().isoformat()
                <= row["trade_date"]
                <= item["current_as_of"].astimezone(ZoneInfo("America/Mexico_City")).date().isoformat()
                and Decimal(row["quantity"]) <= Decimal(item["quantity"])
            ]
        return Response({"account": account.id, **data})


class DriveWealthMultiPreviewView(APIView):
    """Revisión múltiple en memoria; no almacena archivos ni crea asientos."""

    parser_classes = [MultiPartParser]

    def post(self, request):
        account = _own_account(request, request.data.get("account"))
        if account.broker != InvestmentAccount.Broker.GBM_USA:
            raise serializers.ValidationError({"account": "Selecciona una cuenta GBM Trading USA."})
        files = request.FILES.getlist("files")
        if not files or len(files) > 20 or sum(f.size for f in files) > 30 * 1024 * 1024:
            raise serializers.ValidationError({"files": "Adjunta entre 1 y 20 PDF, hasta 30 MB en total."})
        pending = pending_sales(account)
        documents = []
        seen_files = {}
        seen_rows = {}
        for index, upload in enumerate(files):
            try:
                if upload.size > MAX_UPLOAD_BYTES:
                    raise ImportError_("El archivo supera 5 MB.")
                content = upload.read()
                fingerprint = hashlib.sha256(content).hexdigest()
                duplicate_file = seen_files.get(fingerprint)
                seen_files.setdefault(fingerprint, index)
                data = preview_drivewealth(content)
                for row in data["rows"]:
                    key = (
                        row.get("trade_date"),
                        row.get("operation"),
                        row.get("ticker"),
                        Decimal(row["quantity"]),
                        Decimal(row["price"]),
                        row.get("currency"),
                    )
                    row["possible_duplicate"] = key in seen_rows and seen_rows[key] != index
                    seen_rows.setdefault(key, index)
                    row["candidates"] = [
                        item["id"]
                        for item in pending
                        if row["operation"] == "SELL"
                        and row["ticker"] == item["ticker"]
                        and item["previous_as_of"]
                        .astimezone(ZoneInfo("America/Mexico_City"))
                        .date()
                        .isoformat()
                        <= row["trade_date"]
                        <= item["current_as_of"]
                        .astimezone(ZoneInfo("America/Mexico_City"))
                        .date()
                        .isoformat()
                        and Decimal(row["quantity"]) <= Decimal(item["quantity"])
                    ]
                documents.append(
                    {"index": index, "name": upload.name, "duplicate_of": duplicate_file, **data}
                )
            except ImportError_ as exc:
                documents.append({"index": index, "name": upload.name, "error": str(exc)})
        return Response({"account": account.id, "documents": documents})


class DriveWealthImportView(APIView):
    """Lee uno o varios PDF y deja un lote en vista previa (nada llega al libro hasta confirmar)."""

    parser_classes = [MultiPartParser]

    def post(self, request):
        account = _own_account(request, request.data.get("account"))
        files = request.FILES.getlist("files")
        if not files or len(files) > 60 or sum(f.size for f in files) > 60 * 1024 * 1024:
            raise serializers.ValidationError({"files": "Adjunta entre 1 y 60 PDF, hasta 60 MB en total."})
        if any(f.size > MAX_UPLOAD_BYTES for f in files):
            raise serializers.ValidationError({"files": "Cada PDF debe pesar hasta 5 MB."})
        try:
            batch, documents = preview_drivewealth_batch(account, [(f.name, f.read()) for f in files])
        except ImportError_ as exc:
            raise serializers.ValidationError({"detail": str(exc)}) from exc
        return Response({**_batch_data(batch), "documents": documents}, status=status.HTTP_201_CREATED)


class MovementSerializer(serializers.Serializer):
    account = serializers.IntegerField()
    type = serializers.ChoiceField(choices=MOVEMENT_TYPES)
    date = serializers.DateField()
    ticker = serializers.CharField(required=False, allow_blank=True, max_length=20)
    quantity = serializers.DecimalField(
        required=False, max_digits=38, decimal_places=18, min_value=Decimal("1e-8")
    )
    price = serializers.DecimalField(required=False, max_digits=38, decimal_places=10, min_value=Decimal(0))
    fees = serializers.DecimalField(required=False, max_digits=38, decimal_places=10, min_value=Decimal(0))
    amount = serializers.DecimalField(
        required=False, max_digits=38, decimal_places=10, min_value=Decimal("0.0001")
    )
    ratio = serializers.DecimalField(
        required=False, max_digits=38, decimal_places=18, min_value=Decimal("0.000001")
    )
    allow_identical = serializers.BooleanField(required=False, default=False)
    confirm_price = serializers.BooleanField(required=False, default=False)


class MovementCreateView(APIView):
    """Captura manual de compras, ventas, efectivo y splits."""

    def post(self, request):
        ser = MovementSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        account = _own_account(request, ser.validated_data["account"])
        try:
            ref = register_movement(account, ser.validated_data)
        except FarPriceError as exc:
            raise serializers.ValidationError({"detail": str(exc), "code": "far_price"}) from exc
        except ValueError as exc:
            raise serializers.ValidationError({"detail": str(exc)}) from exc
        return Response({"id": ref}, status=status.HTTP_201_CREATED)


class MovementReverseView(APIView):
    """Corrige un movimiento sin borrarlo."""

    def post(self, request, ref):
        try:
            reverse_movement(request.user, ref)
        except LookupError as exc:
            raise NotFound(str(exc)) from exc
        except ValueError as exc:
            raise serializers.ValidationError({"detail": str(exc)}) from exc
        return Response({"id": ref, "status": "REVERSED"})


class SnapshotSyncPlanView(APIView):
    """Comparación y movimientos estimados que llevarían el libro a lo que reporta el XLSX (no escribe)."""

    def get(self, request, pk):
        snap = _get_snapshot(request, pk)
        return Response({**_snapshot_data(snap, reconcile(snap)), "plan": review_plan(snap)})


class SnapshotSyncView(APIView):
    """Aplica al libro el plan que se revisó en pantalla, con respaldo previo."""

    def post(self, request, pk):
        snap = _get_snapshot(request, pk)
        plan = review_plan(snap)
        if not any(not m["blocked"] for m in plan["moves"]):
            raise serializers.ValidationError({"detail": plan["reason"] or "No hay nada que aplicar."})
        token = request.data.get("token") if isinstance(request.data, dict) else None
        if token != plan["token"]:
            raise serializers.ValidationError(
                {"detail": "El plan cambió o no se ha revisado. Vuelve a revisarlo antes de aplicarlo."}
            )
        try:
            backup = backup_database("antes-de-aplicar-excel")
        except (sqlite3.Error, OSError) as exc:
            raise serializers.ValidationError(
                {"detail": "No se pudo respaldar la base; no se aplicó nada."}
            ) from exc
        try:
            result = apply_snapshot_sync(snap)
        except ImportError_ as exc:
            raise serializers.ValidationError({"detail": str(exc)}) from exc
        return Response({"created": len(result["created"]), "backup": backup})
