from django.db import models

from modules.accounts.models import InvestmentAccount
from modules.portfolio.models import CashEvent, Transaction


class ImportBatch(models.Model):
    """Un archivo cargado. El hash SHA-256 impide importar dos veces el mismo archivo."""

    class Status(models.TextChoices):
        PREVIEW = "PREVIEW", "Vista previa"
        CONFIRMED = "CONFIRMED", "Confirmado"

    account = models.ForeignKey(InvestmentAccount, on_delete=models.PROTECT, related_name="import_batches")
    source = models.CharField(max_length=30, default="CSV_CANONICAL")
    adapter_version = models.CharField(max_length=20, default="1")
    filename = models.CharField(max_length=255, blank=True)
    file_sha256 = models.CharField(max_length=64)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PREVIEW)
    created_at = models.DateTimeField(auto_now_add=True)
    confirmed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["account", "file_sha256"], name="uniq_file_per_account")
        ]


class ImportRow(models.Model):
    class Status(models.TextChoices):
        VALID = "VALID", "Válida"
        DUPLICATE = "DUPLICATE", "Duplicada"
        MATCH_MANUAL = "MATCH_MANUAL", "Coincide con captura manual"
        INVALID = "INVALID", "Inválida"
        DISCREPANCY = "DISCREPANCY", "Discrepancia"
        CONFIRMED = "CONFIRMED", "Confirmada"
        LINKED = "LINKED", "Vinculada a captura manual"
        COVERED = "COVERED", "Cubierta por el saldo de apertura"

    batch = models.ForeignKey(ImportBatch, on_delete=models.CASCADE, related_name="rows")
    row_number = models.PositiveIntegerField()
    raw = models.JSONField()  # fila original, sin modificar
    normalized = models.JSONField(null=True, blank=True)
    fingerprint = models.CharField(max_length=64, blank=True)
    status = models.CharField(max_length=15, choices=Status.choices)
    errors = models.JSONField(default=list)
    transaction = models.ForeignKey(Transaction, null=True, blank=True, on_delete=models.PROTECT)
    cash_event = models.ForeignKey(CashEvent, null=True, blank=True, on_delete=models.PROTECT)

    class Meta:
        ordering = ["batch_id", "row_number"]
        constraints = [models.UniqueConstraint(fields=["batch", "row_number"], name="uniq_row_per_batch")]


class ManualImportMatch(models.Model):
    """Vincula una captura manual con la fila importada que la confirma, sin duplicar la venta."""

    manual_transaction = models.OneToOneField(
        Transaction, on_delete=models.PROTECT, related_name="import_match"
    )
    import_row = models.OneToOneField(ImportRow, on_delete=models.PROTECT, related_name="manual_match")
    matched_at = models.DateTimeField(auto_now_add=True)


class DifferenceLink(models.Model):
    """El usuario indica qué operación del libro explica un cambio entre dos reportes. No crea ni modifica
    operaciones: solo reserva esa operación para ese cambio, y se puede quitar."""

    transaction = models.OneToOneField(Transaction, on_delete=models.CASCADE, related_name="difference_link")
    previous_snapshot = models.ForeignKey("PositionSnapshot", on_delete=models.CASCADE, related_name="+")
    current_snapshot = models.ForeignKey("PositionSnapshot", on_delete=models.CASCADE, related_name="+")
    ticker = models.CharField(max_length=20)
    created_at = models.DateTimeField(auto_now_add=True)


class PositionSnapshot(models.Model):
    """Posiciones REPORTADAS por el broker en una fecha. No es historial: sirve para conciliar
    y, solo si el usuario lo confirma, para fijar un saldo de apertura."""

    account = models.ForeignKey(InvestmentAccount, on_delete=models.PROTECT, related_name="snapshots")
    source = models.CharField(max_length=40, default="GBM_USA_PORTFOLIO_XLSX")
    filename = models.CharField(max_length=255, blank=True)
    file_sha256 = models.CharField(max_length=64)
    as_of = models.DateTimeField()
    cash_amount = models.DecimalField(max_digits=38, decimal_places=10, null=True, blank=True)
    cash_currency = models.CharField(max_length=3, default="USD")
    # Filas del archivo que no son posiciones en acciones.
    omitted = models.JSONField(default=list, blank=True)
    opening_applied_at = models.DateTimeField(null=True, blank=True)
    synced_at = models.DateTimeField(null=True, blank=True)  # cuándo se llevó al libro (sync.py)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["account", "file_sha256"], name="uniq_snapshot_file_per_account"),
            models.UniqueConstraint(fields=["account", "as_of"], name="uniq_snapshot_time_per_account"),
        ]


class SnapshotEvidence(models.Model):
    """Otro archivo de la misma fotografía, conservado sin duplicar posiciones ni movimientos."""

    snapshot = models.ForeignKey(PositionSnapshot, on_delete=models.PROTECT, related_name="evidence")
    filename = models.CharField(max_length=255, blank=True)
    file_sha256 = models.CharField(max_length=64)
    cash_amount = models.DecimalField(max_digits=38, decimal_places=10, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["snapshot", "file_sha256"], name="uniq_snapshot_evidence_file")
        ]


class SnapshotLine(models.Model):
    snapshot = models.ForeignKey(PositionSnapshot, on_delete=models.CASCADE, related_name="lines")
    ticker = models.CharField(max_length=20)
    quantity = models.DecimalField(max_digits=38, decimal_places=18)
    average_cost = models.DecimalField(max_digits=38, decimal_places=10, null=True)
    market_price = models.DecimalField(max_digits=38, decimal_places=10, null=True)
    market_value = models.DecimalField(max_digits=38, decimal_places=10, null=True)
    raw = models.JSONField()

    class Meta:
        ordering = ["ticker"]
        constraints = [
            models.UniqueConstraint(fields=["snapshot", "ticker"], name="uniq_ticker_per_snapshot")
        ]


class StatementCash(models.Model):
    """Efectivo que declara un estado de cuenta mensual. Es evidencia para comparar: no crea movimientos."""

    account = models.ForeignKey(InvestmentAccount, on_delete=models.CASCADE, related_name="statement_cash")
    period = models.DateField()  # primer día del mes
    opening = models.DecimalField(max_digits=38, decimal_places=10)
    closing = models.DecimalField(max_digits=38, decimal_places=10)
    deposits = models.DecimalField(max_digits=38, decimal_places=10)
    dividends = models.DecimalField(max_digits=38, decimal_places=10)  # con intereses, según el estado
    withdrawals = models.DecimalField(max_digits=38, decimal_places=10)  # negativo
    filename = models.CharField(max_length=255, blank=True)
    file_sha256 = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-period"]
        constraints = [
            models.UniqueConstraint(fields=["account", "period"], name="uniq_statement_cash_per_month")
        ]
