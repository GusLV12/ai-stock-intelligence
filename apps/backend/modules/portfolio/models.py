from django.db import models
from django.db.models import Q

from modules.accounts.models import InvestmentAccount
from modules.instruments.models import Instrument

QTY = {"max_digits": 38, "decimal_places": 18}
MONEY = {"max_digits": 38, "decimal_places": 10}


class ImmutableQuerySet(models.QuerySet):
    def delete(self):
        raise models.ProtectedError("Los asientos confirmados no se borran; use una reversa.", set())


class Transaction(models.Model):
    """Evento de inversión. Las correcciones se hacen con una reversa, nunca borrando."""

    class Operation(models.TextChoices):
        BUY = "BUY", "Compra"
        SELL = "SELL", "Venta"

    class Status(models.TextChoices):
        CONFIRMED = "CONFIRMED", "Confirmada"
        REVERSED = "REVERSED", "Revertida"

    account = models.ForeignKey(InvestmentAccount, on_delete=models.PROTECT, related_name="transactions")
    instrument = models.ForeignKey(Instrument, on_delete=models.PROTECT, related_name="transactions")
    operation = models.CharField(max_length=10, choices=Operation.choices)
    quantity = models.DecimalField(**QTY)
    price_per_unit = models.DecimalField(**MONEY)
    fees = models.DecimalField(default=0, **MONEY)
    currency = models.CharField(max_length=3)
    executed_at = models.DateTimeField()
    settled_at = models.DateTimeField(null=True, blank=True)
    broker_reference = models.CharField(max_length=100, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.CONFIRMED)

    class Origin(models.TextChoices):
        MANUAL = "MANUAL", "Captura manual"
        IMPORT = "IMPORT", "Importación"
        OPENING = "OPENING", "Saldo de apertura"
        SNAPSHOT = "SNAPSHOT", "Inferido de un reporte de posiciones (estimado)"

    origin = models.CharField(max_length=10, choices=Origin.choices, default=Origin.MANUAL)
    created_at = models.DateTimeField(auto_now_add=True)
    reversed_at = models.DateTimeField(null=True, blank=True)

    objects = ImmutableQuerySet.as_manager()

    class Meta:
        ordering = ["executed_at", "id"]
        constraints = [
            models.CheckConstraint(condition=Q(quantity__gt=0), name="tx_quantity_positive"),
            models.CheckConstraint(condition=Q(price_per_unit__gte=0), name="tx_price_nonneg"),
            models.CheckConstraint(condition=Q(fees__gte=0), name="tx_fees_nonneg"),
        ]

    def delete(self, *args, **kwargs):
        raise models.ProtectedError("Los asientos confirmados no se borran; use una reversa.", {self})


class CashEvent(models.Model):
    """Movimiento de efectivo o dividendo. El importe es siempre positivo; el signo lo da el tipo
    (SIGN). Inmutable como `Transaction`: las correcciones se hacen con una reversa."""

    class Kind(models.TextChoices):
        DEPOSIT = "DEPOSIT", "Depósito"
        WITHDRAWAL = "WITHDRAWAL", "Retiro"
        DIVIDEND = "DIVIDEND", "Dividendo"
        WITHHOLDING = "WITHHOLDING", "Retención de impuestos"

    SIGN = {"DEPOSIT": 1, "WITHDRAWAL": -1, "DIVIDEND": 1, "WITHHOLDING": -1}

    account = models.ForeignKey(InvestmentAccount, on_delete=models.PROTECT, related_name="cash_events")
    kind = models.CharField(max_length=12, choices=Kind.choices)
    instrument = models.ForeignKey(
        Instrument, null=True, blank=True, on_delete=models.PROTECT, related_name="cash_events"
    )
    amount = models.DecimalField(**MONEY)
    currency = models.CharField(max_length=3)
    occurred_at = models.DateTimeField()
    broker_reference = models.CharField(max_length=100, blank=True)
    status = models.CharField(
        max_length=10, choices=Transaction.Status.choices, default=Transaction.Status.CONFIRMED
    )
    origin = models.CharField(max_length=10, choices=Transaction.Origin.choices, default="IMPORT")
    created_at = models.DateTimeField(auto_now_add=True)
    reversed_at = models.DateTimeField(null=True, blank=True)

    objects = ImmutableQuerySet.as_manager()

    class Meta:
        ordering = ["occurred_at", "id"]
        constraints = [models.CheckConstraint(condition=Q(amount__gt=0), name="cash_amount_positive")]

    @property
    def signed_amount(self):
        return self.amount * self.SIGN[self.kind]

    def delete(self, *args, **kwargs):
        raise models.ProtectedError("Los movimientos de efectivo no se borran; use una reversa.", {self})


class ExchangedPesos(models.Model):
    """Pesos que salieron (o llegaron) por un depósito o retiro en dólares. Lo anota el usuario: el estado de cuenta
    no lo trae. Es una nota sobre el movimiento, no un asiento: se puede corregir o quitar."""

    event = models.OneToOneField(CashEvent, on_delete=models.CASCADE, related_name="exchanged")
    pesos = models.DecimalField(**MONEY)
    exchanged_on = models.DateField(null=True, blank=True)  # vacío: el día en que se registraron los dólares
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=Q(pesos__gt=0), name="exchanged_pesos_positive")]


class TaxLot(models.Model):
    """Lote de adquisición (costo contable). El costo incluye la comisión de compra."""

    transaction = models.OneToOneField(Transaction, on_delete=models.PROTECT, related_name="lot")
    account = models.ForeignKey(InvestmentAccount, on_delete=models.PROTECT)
    instrument = models.ForeignKey(Instrument, on_delete=models.PROTECT)
    acquired_at = models.DateTimeField()
    quantity_acquired = models.DecimalField(**QTY)
    quantity_remaining = models.DecimalField(**QTY)
    total_cost = models.DecimalField(**MONEY)  # costo del lote completo, con comisión
    currency = models.CharField(max_length=3)

    class Meta:
        ordering = ["acquired_at", "id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(quantity_remaining__gte=0)
                & Q(quantity_remaining__lte=models.F("quantity_acquired")),
                name="lot_remaining_in_range",
            )
        ]


class LotDisposal(models.Model):
    """Asignación contable de una venta a un lote (FIFO). Capa fiscal va aparte."""

    sale = models.ForeignKey(Transaction, on_delete=models.PROTECT, related_name="disposals")
    lot = models.ForeignKey(TaxLot, on_delete=models.PROTECT, related_name="disposals")
    quantity = models.DecimalField(**QTY)
    cost_basis = models.DecimalField(**MONEY)
    net_proceeds = models.DecimalField(**MONEY)  # ingreso bruto menos comisión de venta asignada

    @property
    def realized_pnl(self):
        return self.net_proceeds - self.cost_basis


class StockSplit(models.Model):
    """Split (o split inverso) de una emisora en una cuenta: multiplica los títulos de los lotes abiertos sin
    cambiar su costo total. `lots_before` guarda las cantidades previas para poder revertirlo exactamente."""

    account = models.ForeignKey(InvestmentAccount, on_delete=models.PROTECT, related_name="splits")
    instrument = models.ForeignKey(Instrument, on_delete=models.PROTECT, related_name="splits")
    ratio = models.DecimalField(**QTY)  # títulos nuevos por cada título anterior (2 = 2:1; 0.1 = 1:10)
    effective_at = models.DateTimeField()
    lots_before = models.JSONField()
    status = models.CharField(
        max_length=10, choices=Transaction.Status.choices, default=Transaction.Status.CONFIRMED
    )
    created_at = models.DateTimeField(auto_now_add=True)
    reversed_at = models.DateTimeField(null=True, blank=True)

    objects = ImmutableQuerySet.as_manager()

    class Meta:
        ordering = ["effective_at", "id"]
        constraints = [models.CheckConstraint(condition=Q(ratio__gt=0), name="split_ratio_positive")]

    def delete(self, *args, **kwargs):
        raise models.ProtectedError("Un split no se borra; use una reversa.", {self})


from .tax_class_models import TaxClass  # noqa: F401  (registra el modelo)
from .tax_year_models import TaxYearRecord  # noqa: F401  (registra el modelo)
