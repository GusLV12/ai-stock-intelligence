"""Captura y corrección de movimientos desde la pantalla. Nunca duplica sin que se pida expresamente.

Vive en `imports` porque comparte con la importación la creación de emisoras de GBM y las reglas de duplicados.
"""

from datetime import date, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.db import transaction as db_transaction
from django.utils import timezone

from modules.accounts.models import InvestmentAccount
from modules.portfolio.models import CashEvent, StockSplit, Transaction
from modules.portfolio.services import (
    LedgerError,
    record_buy,
    record_cash_event,
    record_sell,
    record_split,
    reverse_cash_event,
    reverse_split,
    reverse_transaction,
)
from modules.technical.api import _bulk_bars_for
from modules.technical.split_view import JUMP

from .snapshots import GBM_QUANTITY_SCALE, _find_instrument, create_instrument_for

NY = ZoneInfo("America/New_York")
TRADES = ("BUY", "SELL")
CASH = ("DIVIDEND", "WITHHOLDING", "DEPOSIT", "WITHDRAWAL")
TYPES = (*TRADES, *CASH, "SPLIT")
MAX_BARS = 10**6  # todo el historial: el límite cuenta desde la vela más reciente, no desde la fecha
CLOSE_GAP = 7  # días: sin sesión ese día se compara con el último cierre anterior, si no es más viejo


class FarPriceError(LedgerError):
    """El precio capturado no se parece al cierre: hay que confirmarlo."""


def same_day(day: date, when: datetime) -> bool:
    return when.astimezone(NY).date() == day


def moment(day: date, kind: str) -> datetime:
    """Misma convención que los PDF sin hora: compras a mediodía de Nueva York, ventas al cierre."""
    if kind == "SPLIT":
        clock = time(9)  # surte efecto antes de la apertura
    else:
        clock = time(16) if kind == "SELL" else time(12)
    return datetime.combine(day, clock, NY).astimezone(ZoneInfo("UTC"))


def find_duplicate(account, kind, instrument, day, quantity=None, price=None, amount=None):
    """Movimiento confirmado igual (mismo día, tipo, emisora y cifras), o None."""
    if kind in TRADES:
        rows = Transaction.objects.filter(
            account=account, operation=kind, instrument=instrument, status=Transaction.Status.CONFIRMED
        )
        cents = Decimal("0.0001")
        return next(
            (
                t
                for t in rows
                if same_day(day, t.executed_at)
                and t.quantity == quantity
                and t.price_per_unit.quantize(cents) == price.quantize(cents)
            ),
            None,
        )
    rows = CashEvent.objects.filter(
        account=account, kind=kind, instrument=instrument, status=Transaction.Status.CONFIRMED
    )
    return next((e for e in rows if same_day(day, e.occurred_at) and e.amount == amount), None)


def check_price(instrument, day: date, price: Decimal) -> None:
    """Pide confirmar un precio muy lejano al cierre de ese día (o al último anterior). Sin cierre no opina.

    Usa el mismo límite con el que la evolución supone un split: un error de captura cambiaría ahí los títulos."""
    bars, _ = _bulk_bars_for(
        [instrument.id], MAX_BARS, since=day - timedelta(days=CLOSE_GAP), closes_only=True
    )[instrument.id]
    bar = next((b for b in reversed(bars) if b["date"] <= day), None)
    if bar is None or not bar["close"] or price <= 0:
        return
    # Antes de un split registrado en los cierres vale tanto el precio de entonces como el ajustado.
    bases = {Decimal(str(bar["close"])), Decimal(str(bar["close"] / bar.get("split_factor", 1.0)))}
    if any(max(price / close, close / price) < JUMP for close in bases):
        return
    raise FarPriceError(
        f"El precio está muy lejos del cierre del {bar['date']:%d/%m/%Y}: {bar['close']:,.2f} {instrument.currency}. "
        "Revísalo. Si es correcto, por ejemplo porque después hubo un split, confírmalo y guarda otra vez."
    )


def _instrument(account: InvestmentAccount, ticker: str, may_create: bool):
    if not ticker:
        raise LedgerError("Indica la emisora.")
    ins = _find_instrument(ticker)
    if ins is None:
        if not may_create or account.broker != InvestmentAccount.Broker.GBM_USA:
            raise LedgerError(f"No existe la emisora {ticker} en el libro.")
        return create_instrument_for(ticker)
    if account.broker == InvestmentAccount.Broker.GBM_USA and ins.quantity_scale < GBM_QUANTITY_SCALE:
        ins.quantity_scale = GBM_QUANTITY_SCALE
        ins.save(update_fields=["quantity_scale"])
    return ins


@db_transaction.atomic
def register_movement(account: InvestmentAccount, data: dict) -> str:
    """Registra un movimiento y devuelve su identificador (T…, C… o S…)."""
    kind, day = data["type"], data["date"]
    if day > timezone.now().astimezone(NY).date():
        raise LedgerError("La fecha no puede ser futura.")
    ticker = (data.get("ticker") or "").strip().upper()
    when = moment(day, kind)
    allow = data.get("allow_identical", False)

    if kind == "SPLIT":
        if data.get("ratio") is None:
            raise LedgerError("Indica la razón del split.")
        ins = _instrument(account, ticker, may_create=False)
        split = record_split(account=account, instrument=ins, ratio=data["ratio"], effective_at=when)
        return f"S{split.id}"

    if kind in TRADES:
        quantity, price = data.get("quantity"), data.get("price")
        if quantity is None or price is None:
            raise LedgerError("Una operación necesita títulos y precio.")
        ins = _instrument(account, ticker, may_create=kind == "BUY")
        duplicate = None if allow else find_duplicate(account, kind, ins, day, quantity, price)
        if duplicate:
            _reject_duplicate(f"T{duplicate.id}")
        if not data.get("confirm_price", False):
            check_price(ins, day, price)
        fn = record_buy if kind == "BUY" else record_sell
        tx = fn(
            account=account, instrument=ins, quantity=quantity, price=price,
            fees=data.get("fees") or Decimal(0), executed_at=when, origin="MANUAL",
        )  # fmt: skip
        return f"T{tx.id}"

    amount = data.get("amount")
    if amount is None:
        raise LedgerError("Indica el importe.")
    needs_ticker = kind in ("DIVIDEND", "WITHHOLDING")
    if not needs_ticker and ticker:
        raise LedgerError("Un depósito o retiro no lleva emisora.")
    ins = _instrument(account, ticker, may_create=False) if needs_ticker else None
    duplicate = None if allow else find_duplicate(account, kind, ins, day, amount=amount)
    if duplicate:
        _reject_duplicate(f"C{duplicate.id}")
    event = record_cash_event(
        account=account, kind=kind, amount=amount, occurred_at=when, instrument=ins, origin="MANUAL"
    )
    return f"C{event.id}"


def _reject_duplicate(ref: str):
    raise LedgerError(
        f"Ya existe un movimiento igual ese día ({ref}). Si de verdad fueron dos ejecuciones, "
        "marca «registrar aunque sea idéntico»."
    )


def reverse_movement(user, ref: str) -> None:
    model, reverse = {
        "T": (Transaction, reverse_transaction),
        "C": (CashEvent, reverse_cash_event),
        "S": (StockSplit, reverse_split),
    }.get(ref[:1], (None, None))
    row = None
    if model is not None and ref[1:].isdecimal():
        row = model.objects.filter(pk=int(ref[1:]), account__owner=user).first()
    if row is None:
        raise LookupError("Movimiento no encontrado.")
    reverse(row)
