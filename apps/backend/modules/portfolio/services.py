"""Servicios de dominio del libro de inversiones. Todo el dinero y las cantidades usan Decimal.

Reglas: compras crean lotes (comisión incluida en el costo); ventas consumen lotes FIFO,
la comisión de venta reduce el ingreso; no se permite vender más de lo disponible.
Este es el resultado CONTABLE. El cálculo fiscal (MXN, costo promedio actualizado) es otra capa.
"""

from dataclasses import dataclass
from datetime import datetime
from decimal import ROUND_DOWN, Decimal

from django.db import transaction as db_transaction
from django.utils import timezone

from modules.accounts.models import InvestmentAccount
from modules.instruments.models import Instrument

from .models import CashEvent, LotDisposal, StockSplit, TaxLot, Transaction

ZERO = Decimal(0)
MONEY_PLACES = Decimal(1).scaleb(-10)
CASH_SLACK = Decimal("0.05")  # redondeos del broker


class LedgerError(ValueError):
    pass


def _check_quantity(instrument: Instrument, quantity: Decimal) -> None:
    if quantity <= 0:
        raise LedgerError("La cantidad debe ser mayor que cero.")
    if quantity != quantity.quantize(Decimal(1).scaleb(-instrument.quantity_scale)):
        raise LedgerError(
            f"La cantidad excede la precisión del instrumento ({instrument.quantity_scale} decimales)."
        )


def _check_common(account: InvestmentAccount, instrument: Instrument, currency: str, fees: Decimal):
    if fees < 0:
        raise LedgerError("La comisión no puede ser negativa.")
    if currency != instrument.currency:
        raise LedgerError("La moneda de la operación no coincide con la del instrumento.")


def _check_later_sales(account: InvestmentAccount, instrument: Instrument, executed_at: datetime):
    # Una operación anterior a una venta ya asignada obligaría a reconstruir FIFO.
    if Transaction.objects.filter(
        account=account,
        instrument=instrument,
        operation=Transaction.Operation.SELL,
        status=Transaction.Status.CONFIRMED,
        executed_at__gt=executed_at,
    ).exists():
        raise LedgerError("Hay ventas posteriores; no se puede insertar esta operación sin reconstruir FIFO.")
    if _splits(account, instrument).filter(effective_at__gt=executed_at).exists():
        raise LedgerError("Hay un split posterior; no se puede insertar una operación anterior a él.")


def _splits(account, instrument):
    return StockSplit.objects.filter(
        account=account, instrument=instrument, status=Transaction.Status.CONFIRMED
    )


def leave_research(instrument: Instrument) -> None:
    """Una emisora que el usuario tiene u operó deja de ser solo de investigación."""
    if instrument.research_only:
        instrument.research_only = False
        instrument.save(update_fields=["research_only"])


@db_transaction.atomic
def record_buy(
    *,
    account: InvestmentAccount,
    instrument: Instrument,
    quantity: Decimal,
    price: Decimal,
    executed_at: datetime,
    fees: Decimal = ZERO,
    currency: str | None = None,
    broker_reference: str = "",
    origin: str = "MANUAL",
) -> Transaction:
    currency = currency or instrument.currency
    _check_quantity(instrument, quantity)
    _check_common(account, instrument, currency, fees)
    if price < 0:
        raise LedgerError("El precio no puede ser negativo.")
    _check_later_sales(account, instrument, executed_at)
    leave_research(instrument)
    tx = Transaction.objects.create(
        account=account,
        instrument=instrument,
        operation=Transaction.Operation.BUY,
        quantity=quantity,
        price_per_unit=price,
        fees=fees,
        currency=currency,
        executed_at=executed_at,
        broker_reference=broker_reference,
        origin=origin,
    )
    TaxLot.objects.create(
        transaction=tx,
        account=account,
        instrument=instrument,
        acquired_at=executed_at,
        quantity_acquired=quantity,
        quantity_remaining=quantity,
        total_cost=quantity * price + fees,
        currency=currency,
    )
    return tx


@db_transaction.atomic
def record_sell(
    *,
    account: InvestmentAccount,
    instrument: Instrument,
    quantity: Decimal,
    price: Decimal,
    executed_at: datetime,
    fees: Decimal = ZERO,
    currency: str | None = None,
    broker_reference: str = "",
    origin: str = "MANUAL",
) -> Transaction:
    currency = currency or instrument.currency
    _check_quantity(instrument, quantity)
    _check_common(account, instrument, currency, fees)
    if price < 0:
        raise LedgerError("El precio no puede ser negativo.")
    _check_later_sales(account, instrument, executed_at)

    lots = list(
        TaxLot.objects.select_for_update()
        .filter(
            account=account, instrument=instrument, quantity_remaining__gt=0, acquired_at__lte=executed_at
        )
        .order_by("acquired_at", "id")
    )
    available = sum((lot.quantity_remaining for lot in lots), ZERO)
    if quantity > available:
        raise LedgerError(f"Saldo insuficiente: disponible {available}, solicitado {quantity}.")

    sale = Transaction.objects.create(
        account=account,
        instrument=instrument,
        operation=Transaction.Operation.SELL,
        quantity=quantity,
        price_per_unit=price,
        fees=fees,
        currency=currency,
        executed_at=executed_at,
        broker_reference=broker_reference,
        origin=origin,
    )

    pending = quantity
    fee_left = fees
    for lot in lots:
        if pending == 0:
            break
        take = min(lot.quantity_remaining, pending)
        cost = (lot.total_cost * take / lot.quantity_acquired).quantize(MONEY_PLACES)
        # La comisión se reparte proporcionalmente; el último tramo absorbe el redondeo.
        if take == pending:
            fee_part = fee_left
        else:
            fee_part = (fees * take / quantity).quantize(MONEY_PLACES)
        net = (take * price - fee_part).quantize(MONEY_PLACES)
        LotDisposal.objects.create(sale=sale, lot=lot, quantity=take, cost_basis=cost, net_proceeds=net)
        lot.quantity_remaining -= take
        lot.save(update_fields=["quantity_remaining"])
        pending -= take
        fee_left -= fee_part
    return sale


@dataclass(frozen=True)
class Position:
    quantity: Decimal
    cost_basis: Decimal  # costo contable remanente
    average_cost: Decimal | None
    realized_pnl: Decimal  # ganancia contable realizada acumulada


def get_position(account: InvestmentAccount, instrument: Instrument) -> Position:
    lots = TaxLot.objects.filter(account=account, instrument=instrument, quantity_remaining__gt=0)
    quantity = ZERO
    cost = ZERO
    for lot in lots:
        quantity += lot.quantity_remaining
        cost += lot.total_cost * lot.quantity_remaining / lot.quantity_acquired
    cost = cost.quantize(MONEY_PLACES)
    realized = sum(
        (
            d.realized_pnl
            for d in LotDisposal.objects.filter(
                lot__account=account,
                lot__instrument=instrument,
                sale__status=Transaction.Status.CONFIRMED,  # las de ventas revertidas se conservan, no cuentan
            )
        ),
        ZERO,
    )
    average = (cost / quantity).quantize(MONEY_PLACES) if quantity > 0 else None
    return Position(quantity=quantity, cost_basis=cost, average_cost=average, realized_pnl=realized)


@db_transaction.atomic
def record_cash_event(
    *,
    account: InvestmentAccount,
    kind: str,
    amount: Decimal,
    occurred_at: datetime,
    currency: str = "USD",
    instrument: Instrument | None = None,
    broker_reference: str = "",
    origin: str = "IMPORT",
) -> CashEvent:
    if kind not in CashEvent.SIGN:
        raise LedgerError(f"Tipo de movimiento de efectivo desconocido: {kind!r}.")
    if amount <= 0:
        raise LedgerError("El importe debe ser mayor que cero (el signo lo da el tipo).")
    if kind in (CashEvent.Kind.DIVIDEND, CashEvent.Kind.WITHHOLDING) and instrument is None:
        raise LedgerError("Un dividendo o una retención necesita su emisora.")
    if kind in (CashEvent.Kind.DEPOSIT, CashEvent.Kind.WITHDRAWAL) and instrument is not None:
        raise LedgerError("Un depósito o retiro no lleva emisora.")
    return CashEvent.objects.create(
        account=account, kind=kind, instrument=instrument, amount=amount, currency=currency,
        occurred_at=occurred_at, broker_reference=broker_reference, origin=origin,
    )  # fmt: skip


@db_transaction.atomic
def reverse_transaction(tx: Transaction) -> Transaction:
    """Corrige un asiento sin borrarlo. Compra: solo si ningún título del lote se ha vendido.
    Venta: solo si es la última venta de la emisora (si no, el FIFO posterior quedaría inconsistente)."""
    tx = Transaction.objects.select_for_update().get(pk=tx.pk)
    if tx.status == Transaction.Status.REVERSED:
        raise LedgerError("El movimiento ya fue revertido.")
    if _splits(tx.account, tx.instrument).filter(effective_at__gte=tx.executed_at).exists():
        raise LedgerError("Hay un split posterior; revierte primero el split.")
    if tx.operation == Transaction.Operation.BUY:
        lot = TaxLot.objects.select_for_update().get(transaction=tx)
        if lot.quantity_remaining != lot.quantity_acquired:
            raise LedgerError(
                "No se puede revertir: ya se vendieron títulos de este lote. Revierte antes la venta."
            )
        lot.quantity_remaining = ZERO
        lot.save(update_fields=["quantity_remaining"])
    else:
        later = Transaction.objects.filter(
            account=tx.account, instrument=tx.instrument, operation=Transaction.Operation.SELL,
            status=Transaction.Status.CONFIRMED,
        ).filter(executed_at__gt=tx.executed_at)  # fmt: skip
        later = later | Transaction.objects.filter(
            account=tx.account, instrument=tx.instrument, operation=Transaction.Operation.SELL,
            status=Transaction.Status.CONFIRMED, executed_at=tx.executed_at, id__gt=tx.id,
        )  # fmt: skip
        if later.exists():
            raise LedgerError(
                "No se puede revertir: hay ventas posteriores de la misma emisora; revierte primero esas."
            )
        for disposal in tx.disposals.select_related("lot").select_for_update():
            lot = disposal.lot
            lot.quantity_remaining += disposal.quantity
            lot.save(update_fields=["quantity_remaining"])
        # La asignación por lote NO se borra: es la evidencia de lo que costaba la venta revertida.
    tx.status = Transaction.Status.REVERSED
    tx.reversed_at = timezone.now()
    tx.save(update_fields=["status", "reversed_at"])
    return tx


@db_transaction.atomic
def reverse_cash_event(event: CashEvent) -> CashEvent:
    event = CashEvent.objects.select_for_update().get(pk=event.pk)
    if event.status == Transaction.Status.REVERSED:
        raise LedgerError("El movimiento de efectivo ya fue revertido.")
    event.status = Transaction.Status.REVERSED
    event.reversed_at = timezone.now()
    event.save(update_fields=["status", "reversed_at"])
    return event


def ledger_cash(account: InvestmentAccount, currency: str = "USD") -> dict:
    """Efectivo que implica el libro: depósitos + dividendos − retenciones − retiros + ventas netas −
    compras. `complete` solo es True si el historial puede explicar el saldo: sin aperturas ni movimientos
    estimados, con depósitos registrados y sin que el efectivo haya quedado negativo en ningún momento
    (señal de aportaciones que faltan). Si no, el saldo no es comparable con el del broker."""
    flows, incomplete, deposits = [], False, False
    for ev in CashEvent.objects.filter(
        account=account, currency=currency, status=Transaction.Status.CONFIRMED
    ):
        flows.append((ev.occurred_at, ev.signed_amount))
        deposits = deposits or ev.kind == CashEvent.Kind.DEPOSIT
    for t in Transaction.objects.filter(
        account=account, currency=currency, status=Transaction.Status.CONFIRMED
    ):
        gross = t.quantity * t.price_per_unit
        amount = gross - t.fees if t.operation == Transaction.Operation.SELL else -(gross + t.fees)
        flows.append((t.executed_at, amount))
        incomplete = incomplete or t.origin in (Transaction.Origin.OPENING, Transaction.Origin.SNAPSHOT)
    total, short = ZERO, False
    # En un mismo instante, primero las entradas.
    for _, amount in sorted(flows, key=lambda f: (f[0], f[1] < 0)):
        total += amount
        short = short or total < -CASH_SLACK
    complete = deposits and not incomplete and not short
    return {"amount": total.quantize(MONEY_PLACES), "complete": complete}


@db_transaction.atomic
def record_split(
    *, account: InvestmentAccount, instrument: Instrument, ratio: Decimal, effective_at: datetime
) -> StockSplit:
    if ratio <= 0 or ratio == 1:
        raise LedgerError("La razón del split debe ser positiva y distinta de 1.")
    if _splits(account, instrument).filter(effective_at__gte=effective_at).exists():
        raise LedgerError("Ya hay un split registrado en esa fecha o después.")
    if Transaction.objects.filter(
        account=account, instrument=instrument, status=Transaction.Status.CONFIRMED,
        executed_at__gt=effective_at,
    ).exists():  # fmt: skip
        raise LedgerError("Hay operaciones posteriores al split; revierte esas primero.")
    lots = list(
        TaxLot.objects.select_for_update().filter(
            account=account, instrument=instrument, quantity_remaining__gt=0
        )
    )
    if not lots:
        raise LedgerError("No hay títulos de esta emisora para aplicar un split.")
    step = Decimal(1).scaleb(-instrument.quantity_scale)
    before = []
    for lot in lots:
        before.append([lot.id, str(lot.quantity_acquired), str(lot.quantity_remaining)])
        lot.quantity_acquired = (lot.quantity_acquired * ratio).quantize(step, rounding=ROUND_DOWN)
        lot.quantity_remaining = (lot.quantity_remaining * ratio).quantize(step, rounding=ROUND_DOWN)
        if lot.quantity_acquired <= 0:
            raise LedgerError("Con esa razón un lote quedaría sin títulos.")
        lot.save(update_fields=["quantity_acquired", "quantity_remaining"])
    return StockSplit.objects.create(
        account=account, instrument=instrument, ratio=ratio, effective_at=effective_at, lots_before=before
    )


@db_transaction.atomic
def reverse_split(split: StockSplit) -> StockSplit:
    split = StockSplit.objects.select_for_update().get(pk=split.pk)
    if split.status == Transaction.Status.REVERSED:
        raise LedgerError("El split ya fue revertido.")
    later = Transaction.objects.filter(
        account=split.account, instrument=split.instrument, status=Transaction.Status.CONFIRMED,
        executed_at__gt=split.effective_at,
    )  # fmt: skip
    if (
        later.exists()
        or _splits(split.account, split.instrument).filter(effective_at__gt=split.effective_at).exists()
    ):
        raise LedgerError("Hay movimientos posteriores al split; revierte esos primero.")
    for lot_id, acquired, remaining in split.lots_before:
        TaxLot.objects.filter(pk=lot_id).update(
            quantity_acquired=Decimal(acquired), quantity_remaining=Decimal(remaining)
        )
    split.status = Transaction.Status.REVERSED
    split.reversed_at = timezone.now()
    split.save(update_fields=["status", "reversed_at"])
    return split
