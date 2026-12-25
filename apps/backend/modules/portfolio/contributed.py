"""Cuánto dinero has metido: depósitos menos retiros del libro, más lo que falta por registrar.

Si a fin de cuentas las compras superan al efectivo que explica el libro, alguien puso ese dinero: es una aportación
que todavía no aparece, por ejemplo la de un mes sin estado de cuenta. Se estima con ese faltante y siempre se dice
aparte. Un faltante pasajero no cuenta: el broker registra algunos depósitos días después de la compra. Con un saldo
de apertura o sin depósitos no hay cifra: no se inventa.
"""

from collections import defaultdict
from decimal import Decimal

from modules.accounts.models import InvestmentAccount

from .fiscal import FixRates
from .models import CashEvent, Transaction
from .services import CASH_SLACK, ledger_cash

ZERO = Decimal(0)
CENT = Decimal("0.01")
OPENING = "El libro empieza con un saldo de apertura: no se sabe cuánto dinero metiste antes."
NO_DEPOSITS = "El libro no tiene los depósitos de esta inversión."


def contributed(user) -> dict:
    """{moneda: {deposits, withdrawals, recorded, unrecorded, invested, recorded_mxn, from, to, reason}}, sin redondear."""
    moved = defaultdict(list)  # moneda -> depósitos y retiros
    accounts, funded, opened = defaultdict(set), defaultdict(set), set()
    confirmed = {"account__owner": user, "status": Transaction.Status.CONFIRMED}
    for e in CashEvent.objects.filter(
        **confirmed, kind__in=(CashEvent.Kind.DEPOSIT, CashEvent.Kind.WITHDRAWAL)
    ).order_by("occurred_at", "id"):
        moved[e.currency].append(e)
        accounts[e.currency].add(e.account_id)
        if e.kind == CashEvent.Kind.DEPOSIT:
            funded[e.currency].add(e.account_id)
    traded = Transaction.objects.filter(**confirmed).order_by()
    for currency, account, origin in traded.values_list("currency", "account_id", "origin").distinct():
        accounts[currency].add(account)
        if origin == Transaction.Origin.OPENING:
            opened.add(currency)
    owned = InvestmentAccount.objects.filter(owner=user).in_bulk()
    rates, out = FixRates(), {}
    for currency, ids in accounts.items():
        events = moved[currency]
        deposits = sum((e.signed_amount for e in events if e.kind == CashEvent.Kind.DEPOSIT), ZERO)
        withdrawals = -sum((e.signed_amount for e in events if e.kind == CashEvent.Kind.WITHDRAWAL), ZERO)
        reason = OPENING if currency in opened else NO_DEPOSITS if ids - funded[currency] else None
        # Por cuenta: el efectivo sin invertir de una no paga las compras de otra.
        missing = [-ledger_cash(owned[i], currency)["amount"] for i in ids]
        unrecorded = None if reason else sum((m for m in missing if m > CASH_SLACK), ZERO)
        pesos = [(e.signed_amount, rates.get(currency, e.occurred_at)) for e in events]
        out[currency] = {
            "deposits": deposits,
            "withdrawals": withdrawals,
            "recorded": deposits - withdrawals,
            "unrecorded": unrecorded,
            "invested": None if reason else deposits - withdrawals + unrecorded,
            "recorded_mxn": None
            if not events or currency == "MXN" or any(rate is None for _, rate in pesos)
            else sum((amount * rate for amount, rate in pesos), ZERO),
            "from": events[0].occurred_at if events else None,
            "to": events[-1].occurred_at if events else None,
            "reason": reason,
        }
    return out


def public(found: dict | None, gain) -> dict | None:
    """Con dos decimales y la ganancia total como porcentaje de lo metido."""
    if found is None:
        return None
    out = {k: str(v.quantize(CENT)) if isinstance(v, Decimal) else v for k, v in found.items()}
    invested = found["invested"]
    known = gain is not None and invested is not None and invested > 0
    return out | {"gain_pct": str((gain / invested * 100).quantize(CENT)) if known else None}
