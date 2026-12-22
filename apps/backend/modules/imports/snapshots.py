"""Snapshots de posiciones del broker: importación, conciliación y saldo de apertura explícito."""

from datetime import datetime
from decimal import Decimal

from django.db import IntegrityError
from django.db import transaction as db_transaction
from django.utils import timezone

from modules.accounts.models import InvestmentAccount
from modules.instruments.known import asset_class_for
from modules.instruments.models import Instrument, InstrumentIdentifier
from modules.portfolio.models import TaxLot
from modules.portfolio.services import get_position, leave_research, record_buy
from modules.pricing.models import MarketPrice
from modules.pricing.services import record_price

from .gbm_positions import as_of_from_filename, parse_portfolio_xlsx
from .models import PositionSnapshot, SnapshotEvidence, SnapshotLine
from .services import ImportError_

QTY_TOLERANCE = Decimal("0.00000001")  # GBM reporta títulos con 8 decimales
COST_TOLERANCE = Decimal("0.005")  # costo promedio reportado a centavos
GBM_QUANTITY_SCALE = 8


def snapshot_cash(snapshot):
    """No ofrece un saldo como completo si otra copia de la misma fecha lo contradice o lo omite."""
    if any(
        value != snapshot.cash_amount for value in snapshot.evidence.values_list("cash_amount", flat=True)
    ):
        return None, True
    return snapshot.cash_amount, False


def _find_instrument(ticker: str) -> Instrument | None:
    ident = (
        InstrumentIdentifier.objects.filter(kind="TICKER", value__iexact=ticker)
        .select_related("instrument")
        .first()
    )
    return ident.instrument if ident else None


def ticker_of(instrument: Instrument) -> str:
    """Símbolo de una emisora del libro; su nombre puede ser la razón social."""
    ident = instrument.identifiers.filter(kind="TICKER").order_by("id").first()
    return ident.value if ident else instrument.name


def create_instrument_for(ticker: str) -> Instrument:
    """Emisora nueva de GBM USA (acciones/ETF en USD, con 8 decimales de títulos)."""
    ins = Instrument.objects.create(
        asset_class=asset_class_for(ticker),
        name=ticker,
        market="USA (GBM)",
        currency="USD",
        quantity_scale=GBM_QUANTITY_SCALE,
    )
    InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value=ticker)
    return ins


@db_transaction.atomic
def import_snapshot(
    account: InvestmentAccount, content: bytes, filename: str = "", as_of: datetime | None = None
) -> PositionSnapshot:
    if account.broker != InvestmentAccount.Broker.GBM_USA:
        raise ImportError_("Este formato solo aplica a cuentas de GBM Trading USA.")
    parsed = parse_portfolio_xlsx(content)
    if PositionSnapshot.objects.filter(account=account, file_sha256=parsed["sha256"]).exists():
        raise ImportError_("Este archivo ya fue cargado para esta cuenta.")
    as_of = as_of or as_of_from_filename(filename)
    if as_of is None:
        raise ImportError_("Indica la fecha del reporte (as_of); el nombre del archivo no la trae.")
    if as_of.tzinfo is None:
        raise ImportError_("La fecha del reporte debe incluir zona horaria.")
    existing_snapshot = PositionSnapshot.objects.filter(account=account, as_of=as_of).first()
    if existing_snapshot is not None:
        old = {line.ticker: line for line in existing_snapshot.lines.all()}
        fields = ("quantity", "average_cost", "market_price", "market_value")
        if set(old) != {line["ticker"] for line in parsed["lines"]} or any(
            any(getattr(old[line["ticker"]], field) != line[field] for field in fields)
            for line in parsed["lines"]
            if line["ticker"] in old
        ):
            raise ImportError_(
                "Ya existe un reporte con la misma fecha y hora y posiciones distintas; revisa ambas fuentes."
            )
        if parsed["cash"] == existing_snapshot.cash_amount:
            raise ImportError_(
                "Ya existe un reporte para esta cuenta con la misma fecha y hora; revisa el reporte guardado."
            )
        _, created = SnapshotEvidence.objects.get_or_create(
            snapshot=existing_snapshot,
            file_sha256=parsed["sha256"],
            defaults={"filename": filename[:255], "cash_amount": parsed["cash"]},
        )
        if not created:
            raise ImportError_("Este archivo ya fue cargado para esta cuenta.")
        return existing_snapshot
    for line in parsed["lines"]:
        ins = _find_instrument(line["ticker"])
        if ins is None or line["market_price"] is None:
            continue
        existing = MarketPrice.objects.filter(
            instrument=ins, provider="GBM_REPORT", observed_at=as_of
        ).first()
        if existing is not None and existing.price != line["market_price"]:
            raise ImportError_("Existe un precio distinto para la misma emisora y fecha; revisa el reporte.")
    try:
        with db_transaction.atomic():
            snap = PositionSnapshot.objects.create(
                account=account, filename=filename[:255], file_sha256=parsed["sha256"], as_of=as_of,
                cash_amount=parsed["cash"], omitted=parsed["omitted"],
            )  # fmt: skip
    except IntegrityError as exc:
        raise ImportError_("Ya existe un reporte para esta cuenta y fecha o archivo.") from exc
    SnapshotLine.objects.bulk_create(SnapshotLine(snapshot=snap, **ln) for ln in parsed["lines"])
    for line in parsed["lines"]:
        if ins := _find_instrument(line["ticker"]):
            leave_research(ins)
    ingest_prices(snap)
    return snap


def ingest_prices(snapshot: PositionSnapshot) -> int:
    """Registra los precios del reporte como observaciones (proveedor GBM_REPORT, hora del reporte).
    Solo para instrumentos que ya existen; es idempotente."""
    count = 0
    for line in snapshot.lines.all():
        ins = _find_instrument(line.ticker)
        if ins is None or line.market_price is None:
            continue
        price, created = record_price(ins, line.market_price, "GBM_REPORT", snapshot.as_of)
        if price.price != line.market_price:
            raise ImportError_("Existe un precio distinto para la misma emisora y fecha; revisa el reporte.")
        count += int(created)
    return count


def reconcile(snapshot: PositionSnapshot) -> list[dict]:
    """Compara lo reportado con lo que el libro calcula. Estados: ok, diferencia, falta_en_libro,
    falta_en_reporte (plan 14.3). Un snapshot sin historial dará 'falta_en_libro' en todo."""
    account = snapshot.account
    out, seen = [], set()
    for line in snapshot.lines.all():
        ins = _find_instrument(line.ticker)
        row = {
            "ticker": line.ticker,
            "reported_quantity": line.quantity,
            "reported_average_cost": line.average_cost,
            "ledger_quantity": Decimal(0),
            "ledger_average_cost": None,
            "quantity_diff": line.quantity,
            "status": "falta_en_libro",
        }
        if ins is not None:
            seen.add(ins.id)
            pos = get_position(account, ins)
            row.update(
                ledger_quantity=pos.quantity,
                ledger_average_cost=pos.average_cost,
                quantity_diff=line.quantity - pos.quantity,
            )
            if pos.quantity > 0:
                cost_ok = (
                    line.average_cost is None
                    or pos.average_cost is None
                    or abs(line.average_cost - pos.average_cost) <= COST_TOLERANCE
                )
                same_qty = abs(row["quantity_diff"]) <= QTY_TOLERANCE
                row["status"] = "ok" if same_qty and cost_ok else "diferencia"
        out.append(row)
    for pair in (
        TaxLot.objects.filter(account=account, quantity_remaining__gt=0)
        .order_by()  # el orden por fecha del lote entraría en el DISTINCT y repetiría la emisora
        .values_list("instrument_id", flat=True)
        .distinct()
    ):
        if pair in seen:
            continue
        ins = Instrument.objects.get(pk=pair)
        pos = get_position(account, ins)
        out.append(
            {
                "ticker": ticker_of(ins), "reported_quantity": Decimal(0), "reported_average_cost": None,
                "ledger_quantity": pos.quantity, "ledger_average_cost": pos.average_cost,
                "quantity_diff": -pos.quantity, "status": "falta_en_reporte",
            }
        )  # fmt: skip
    return out


@db_transaction.atomic
def apply_opening_balances(snapshot: PositionSnapshot) -> dict:
    """Crea lotes de apertura con el costo promedio reportado. SOLO para emisoras sin posición en el
    libro (nunca suma sobre historial existente). El lote queda con origen OPENING: la fecha de
    adquisición real se desconoce y el costo es el promedio redondeado a centavos."""
    snapshot = PositionSnapshot.objects.select_for_update().get(pk=snapshot.pk)
    if snapshot.opening_applied_at:
        raise ImportError_("El saldo de apertura de este reporte ya fue aplicado.")
    created, skipped = [], []
    for line in snapshot.lines.all():
        ins = _find_instrument(line.ticker)
        if ins is not None and get_position(snapshot.account, ins).quantity > 0:
            skipped.append({"ticker": line.ticker, "reason": "ya tiene posición en el libro"})
            continue
        if line.average_cost is None or line.quantity <= 0:
            skipped.append({"ticker": line.ticker, "reason": "sin costo promedio o cantidad cero"})
            continue
        if ins is None:
            ins = create_instrument_for(line.ticker)
        elif ins.quantity_scale < GBM_QUANTITY_SCALE:
            ins.quantity_scale = GBM_QUANTITY_SCALE
            ins.save(update_fields=["quantity_scale"])
        record_buy(
            account=snapshot.account, instrument=ins, quantity=line.quantity, price=line.average_cost,
            executed_at=snapshot.as_of, origin="OPENING",
            broker_reference=f"OPENING-{snapshot.id}-{line.ticker}",
        )  # fmt: skip
        created.append(line.ticker)
    snapshot.opening_applied_at = timezone.now()
    snapshot.save(update_fields=["opening_applied_at"])
    ingest_prices(snapshot)  # ahora existen las emisoras nuevas
    return {"created": created, "skipped": skipped}
