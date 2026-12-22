"""Sincroniza el libro con un reporte de posiciones de GBM (XLSX).

El XLSX trae cuántos títulos (con fracciones) hay de cada emisora y su costo promedio. La diferencia contra
el libro se convierte en compras y ventas. Son movimientos ESTIMADOS: el reporte no trae fecha, precio de
venta ni comisiones, así que se marcan con origen SNAPSHOT y, cuando llegue el PDF con el dato real, se
revierten y se reemplazan. Nada se aplica sin plan visible, y la aplicación es atómica.
"""

import hashlib
import json
from decimal import Decimal

from django.db import transaction as db_transaction
from django.utils import timezone

from modules.portfolio.models import Transaction
from modules.portfolio.services import LedgerError, get_position, ledger_cash, record_buy, record_sell
from modules.pricing.services import latest_price

from .models import PositionSnapshot
from .services import ImportError_
from .snapshots import (
    GBM_QUANTITY_SCALE,
    QTY_TOLERANCE,
    _find_instrument,
    create_instrument_for,
    ingest_prices,
    reconcile,
    snapshot_cash,
    ticker_of,
)

ZERO = Decimal(0)
CASH_TOLERANCE = Decimal("0.05")


def _validate(snapshot: PositionSnapshot) -> None:
    from modules.accounts.models import InvestmentAccount

    if snapshot.account.broker != InvestmentAccount.Broker.GBM_USA:
        raise ImportError_("Este formato solo aplica a cuentas de GBM Trading USA.")
    if snapshot.synced_at:
        raise ImportError_("Este reporte ya se sincronizó con el libro.")
    newer = PositionSnapshot.objects.filter(
        account=snapshot.account, synced_at__isnull=False, as_of__gt=snapshot.as_of
    )
    if newer.exists():  # aunque no haya generado movimientos, ya es la verdad más reciente
        raise ImportError_("Ya hay movimientos o reportes aplicados posteriores a este reporte.")
    later = Transaction.objects.filter(
        account=snapshot.account, status=Transaction.Status.CONFIRMED, executed_at__gt=snapshot.as_of
    )
    if later.exists():
        raise ImportError_(
            "El libro ya tiene movimientos posteriores a este reporte; sincroniza con el reporte más reciente."
        )


def plan_snapshot_sync(snapshot: PositionSnapshot) -> dict:
    """Calcula (sin escribir) los movimientos que llevarían el libro a lo que reporta GBM."""
    _validate(snapshot)
    account = snapshot.account
    moves, seen = [], set()
    for line in snapshot.lines.all():
        ins = _find_instrument(line.ticker)
        pos = get_position(account, ins) if ins else None
        ledger_q = pos.quantity if pos else ZERO
        if ins is not None:
            seen.add(ins.id)
        diff = line.quantity - ledger_q
        if abs(diff) <= QTY_TOLERANCE:
            continue
        if diff > 0:
            blocked = _blocked_reason(line, pos, diff)
            price, how = (None, "") if blocked else _estimate_buy_price(line, pos, diff)
            move = _move(line.ticker, "BUY", diff, price, how, ledger_q, line.quantity, ins is None)
            move["blocked"] = blocked
            moves.append(move)
        else:
            price, how = _estimate_sell_price(ins, pos, line.market_price)
            move = _move(line.ticker, "SELL", -diff, price, how, ledger_q, line.quantity, False)
            move["blocked"] = _reverse_split_reason(line, pos)
            moves.append(move)
    # Emisoras con posición en el libro que el reporte ya no trae: se vendieron completas.
    from modules.portfolio.models import TaxLot

    for ins_id in (
        TaxLot.objects.filter(account=account, quantity_remaining__gt=0)
        .order_by()
        .values_list("instrument_id", flat=True)
        .distinct()
    ):
        if ins_id in seen:
            continue
        from modules.instruments.models import Instrument

        ins = Instrument.objects.get(pk=ins_id)
        pos = get_position(account, ins)
        price, how = _estimate_sell_price(ins, pos, None)
        moves.append(_move(ticker_of(ins), "SELL", pos.quantity, price, how, pos.quantity, ZERO, False))
    moves.sort(key=lambda m: (m["action"] != "SELL", m["ticker"]))
    return {
        "snapshot": snapshot.id,
        "account": snapshot.account_id,
        "as_of": snapshot.as_of,
        "moves": moves,
        "summary": {
            "buys": sum(m["action"] == "BUY" and not m["blocked"] for m in moves),
            "sells": sum(m["action"] == "SELL" and not m["blocked"] for m in moves),
            "new_instruments": sum(m["new_instrument"] for m in moves),
            "blocked": sum(bool(m["blocked"]) for m in moves),
        },
        "note": (
            "Movimientos estimados: la fecha es la del reporte y el precio se infiere del costo promedio "
            "(compras) o del último precio conocido (ventas). Se reemplazan al anexar el PDF con el dato real."
        ),
    }


def _move(ticker, action, quantity, price, how, ledger_q, reported_q, new_instrument):
    return {
        "ticker": ticker,
        "action": action,
        "quantity": str(quantity),
        "price": None if price is None else str(price),
        "price_basis": how,
        "blocked": None,
        "estimated": True,
        "ledger_quantity": str(ledger_q),
        "reported_quantity": str(reported_q),
        "new_instrument": new_instrument,
    }


def _blocked_reason(line, pos, diff: Decimal) -> str | None:
    """Aumentos que no se pueden explicar como una compra: split o costo implícito imposible."""
    if pos is None or pos.quantity == 0 or line.average_cost is None:
        return None
    reported_cost = line.quantity * line.average_cost
    factor = line.quantity / pos.quantity
    if factor >= Decimal("1.5") and abs(reported_cost - pos.cost_basis) <= pos.cost_basis / 100:
        return f"Posible split ({factor:.2f}x títulos con el mismo costo total): no se registra como compra."
    if reported_cost - pos.cost_basis <= 0:
        return "El costo reportado no alcanza a explicar los títulos nuevos: revisa la emisora."
    return None


def _reverse_split_reason(line, pos) -> str | None:
    """Menos títulos con el mismo costo total: una venta parcial habría bajado también el costo."""
    if line.average_cost is None or line.quantity <= 0 or pos.quantity < line.quantity * Decimal("1.5"):
        return None
    if abs(line.quantity * line.average_cost - pos.cost_basis) > pos.cost_basis / 100:
        return None
    return (
        f"Posible split inverso (1 título por cada {pos.quantity / line.quantity:.2f} con el mismo costo total): "
        "no se registra como venta."
    )


def _estimate_buy_price(line, pos, diff: Decimal) -> tuple[Decimal, str]:
    """Costo implícito de lo comprado: (costo total reportado − costo del libro) / títulos nuevos."""
    if line.average_cost is not None:
        if pos is None or pos.quantity == 0:
            return line.average_cost, "costo promedio reportado"
        implied = (line.quantity * line.average_cost - pos.cost_basis) / diff
        if implied > 0:
            return implied.quantize(Decimal("0.0001")), "costo implícito (promedio reportado − libro)"
    if line.market_price is not None:
        return line.market_price, "precio de mercado del reporte"
    raise ImportError_(f"{line.ticker}: el reporte no trae costo ni precio para estimar la compra.")


def _estimate_sell_price(ins, pos, report_price) -> tuple[Decimal, str]:
    if report_price is not None:
        return report_price, "precio de mercado del reporte"
    last = latest_price(ins) if ins is not None else None
    if last is not None:
        return last.price, f"último precio conocido ({last.provider})"
    if pos is not None and pos.average_cost is not None:
        return pos.average_cost, "costo promedio del libro (sin ganancia)"
    raise ImportError_("No hay precio para estimar la venta.")


@db_transaction.atomic
def apply_snapshot_sync(snapshot: PositionSnapshot) -> dict:
    snapshot = PositionSnapshot.objects.select_for_update().select_related("account").get(pk=snapshot.pk)
    plan = plan_snapshot_sync(snapshot)
    created = []
    # Primero las ventas: liberan lotes y no chocan con compras del mismo reporte.
    skipped = {m["ticker"] for m in plan["moves"] if m["blocked"]}
    for move in (m for m in plan["moves"] if not m["blocked"]):
        ins = _find_instrument(move["ticker"])
        if ins is None:
            ins = create_instrument_for(move["ticker"])
        elif ins.quantity_scale < GBM_QUANTITY_SCALE:
            ins.quantity_scale = GBM_QUANTITY_SCALE
            ins.save(update_fields=["quantity_scale"])
        fn = record_buy if move["action"] == "BUY" else record_sell
        try:
            tx = fn(
                account=snapshot.account, instrument=ins, quantity=Decimal(move["quantity"]),
                price=Decimal(move["price"]), executed_at=snapshot.as_of, origin="SNAPSHOT",
                broker_reference=f"SNAPSHOT-{snapshot.id}-{move['ticker']}",
            )  # fmt: skip
        except LedgerError as exc:
            raise ImportError_(f"{move['ticker']}: {exc}") from exc
        created.append({"ticker": move["ticker"], "action": move["action"], "transaction": tx.id})
    # El resultado debe coincidir en cantidades con el reporte; si no, se deshace todo.
    bad = [
        r["ticker"]
        for r in reconcile(snapshot)
        if abs(r["quantity_diff"]) > QTY_TOLERANCE and r["ticker"] not in skipped
    ]
    if bad:
        raise ImportError_("La sincronización no cuadra con el reporte: " + ", ".join(sorted(set(bad))))
    ingest_prices(
        snapshot
    )  # las emisoras nuevas ya existen: guardar sus precios del reporte (base de ventas futuras)
    if not skipped:  # con emisoras sin resolver el reporte sigue pendiente
        snapshot.synced_at = timezone.now()
        snapshot.save(update_fields=["synced_at"])
    return {"created": created, "summary": plan["summary"]}


def plan_token(moves: list) -> str:
    """Huella de lo que se mostró: si el plan cambia, hay que volver a revisarlo antes de aplicarlo."""
    seen = [(m["ticker"], m["action"], m["quantity"], m["price"], bool(m["blocked"])) for m in moves]
    return hashlib.sha256(json.dumps(seen).encode()).hexdigest()


def review_plan(snapshot: PositionSnapshot) -> dict:
    """Plan para revisar en pantalla (no escribe). `reason` explica por qué no se puede aplicar."""
    differs = any(abs(r["quantity_diff"]) > QTY_TOLERANCE for r in reconcile(snapshot))
    plan = {"matches": not differs, "moves": [], "token": None, "reason": None}
    if not differs:
        return plan
    newer = PositionSnapshot.objects.filter(account=snapshot.account, as_of__gt=snapshot.as_of)
    if newer.exists():
        return {**plan, "reason": "Hay un reporte más reciente; el libro se ajusta solo con el último."}
    try:
        moves = plan_snapshot_sync(snapshot)["moves"]
    except ImportError_ as exc:
        return {**plan, "reason": str(exc)}
    return {**plan, "moves": moves, "token": plan_token(moves)}


def reconcile_cash(snapshot: PositionSnapshot) -> dict:
    """Efectivo del reporte contra el que implica el libro. Solo es comparable si el libro es completo
    (sin aperturas ni movimientos estimados); si no, se dice, no se inventa."""
    reported, conflict = snapshot_cash(snapshot)
    ledger = ledger_cash(snapshot.account, snapshot.cash_currency)
    if conflict:
        return {
            "status": "no_comparable",
            "reported": None,
            **_cash_ledger(ledger),
            "reason": "Los archivos de la misma fecha no coinciden sobre el efectivo; revisa ambas fuentes.",
        }
    if reported is None:
        return {"status": "sin_dato", "reported": None, **_cash_ledger(ledger)}
    if not ledger["complete"]:
        return {
            "status": "no_comparable",
            "reported": str(reported),
            **_cash_ledger(ledger),
            "reason": "El historial del libro no explica el saldo (apertura, estimados o faltan depósitos); no es comparable.",
        }
    status = "ok" if abs(reported - ledger["amount"]) <= CASH_TOLERANCE else "diferencia"
    return {"status": status, "reported": str(reported), **_cash_ledger(ledger)}


def _cash_ledger(ledger):
    return {
        "ledger": str(ledger["amount"]) if ledger["complete"] else None,
        "ledger_complete": ledger["complete"],
    }
