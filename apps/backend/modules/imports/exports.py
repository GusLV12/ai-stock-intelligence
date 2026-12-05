"""Exportación de movimientos en el mismo formato canónico que se importa (ida y vuelta)."""

import csv
import io
import json
from datetime import UTC

from modules.accounts.models import InvestmentAccount
from modules.instruments.models import InstrumentIdentifier
from modules.portfolio.api import _csv_text
from modules.portfolio.models import CashEvent, StockSplit, Transaction

from .services import COLUMNS, _s


def _rows(account: InvestmentAccount):
    txs = (
        Transaction.objects.filter(account=account, status=Transaction.Status.CONFIRMED)
        .select_related("instrument")
        .order_by("executed_at", "id")
    )
    tickers = {
        i.instrument_id: i.value
        for i in InstrumentIdentifier.objects.filter(
            kind="TICKER", instrument__in={t.instrument for t in txs}
        )
    }
    for t in txs:
        yield {
            "operation": t.operation,
            "ticker": tickers.get(t.instrument_id, ""),
            "quantity": _s(t.quantity),
            "price": _s(t.price_per_unit),
            "fees": _s(t.fees),
            "currency": t.currency,
            "executed_at": t.executed_at.astimezone(UTC).isoformat().replace("+00:00", "Z"),
            "broker_reference": t.broker_reference,
            "origin": t.origin,
        }


def _cash_rows(account: InvestmentAccount):
    """Dividendos, retenciones, depósitos y retiros. Solo van en el JSON: el CSV es el formato de
    operaciones que se puede volver a importar."""
    events = CashEvent.objects.filter(account=account, status=Transaction.Status.CONFIRMED)
    tickers = dict(InstrumentIdentifier.objects.filter(kind="TICKER").values_list("instrument_id", "value"))
    for e in events.order_by("occurred_at", "id"):
        yield {
            "kind": e.kind,
            "ticker": tickers.get(e.instrument_id, ""),
            "amount": _s(e.amount),
            "currency": e.currency,
            "occurred_at": e.occurred_at.astimezone(UTC).isoformat().replace("+00:00", "Z"),
            "broker_reference": e.broker_reference,
        }


def export_csv(account: InvestmentAccount) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=COLUMNS, lineterminator="\n")
    writer.writeheader()
    # Los textos libres se neutralizan para que una hoja de cálculo no los ejecute como fórmula.
    writer.writerows(
        {**row, "broker_reference": _csv_text(row["broker_reference"]), "ticker": _csv_text(row["ticker"])}
        for row in _rows(account)
    )
    return buf.getvalue()


def export_json(account: InvestmentAccount) -> str:
    payload = {
        "schema_version": 1,
        "account": {"name": account.name, "broker": account.broker, "base_currency": account.base_currency},
        "transactions": list(_rows(account)),
        "cash_events": list(_cash_rows(account)),
        "splits": [
            {
                "ticker": s.instrument.identifiers.filter(kind="TICKER")
                .values_list("value", flat=True)
                .first(),
                "ratio": _s(s.ratio),
                "effective_at": s.effective_at.astimezone(UTC).isoformat().replace("+00:00", "Z"),
            }
            for s in StockSplit.objects.filter(account=account, status=Transaction.Status.CONFIRMED)
        ],
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)
