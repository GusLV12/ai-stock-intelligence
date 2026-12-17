"""Operaciones documentadas por PDF que no se sumaron al libro contable."""

from modules.imports.models import ImportBatch, ImportRow

from .models import Transaction


def covered_pdf_trades(user, account_ids=None):
    """Una fila por referencia y cuenta, siempre limitada al propietario y las cuentas autorizadas."""
    rows = (
        ImportRow.objects.filter(
            batch__account__owner=user,
            batch__source="DRIVEWEALTH_PDF",
            batch__status=ImportBatch.Status.CONFIRMED,
            status=ImportRow.Status.COVERED,
        )
        .select_related("batch__account")
        .order_by("id")
    )
    trades = Transaction.objects.filter(account__owner=user, status=Transaction.Status.CONFIRMED)
    if account_ids is not None:
        ids = list(account_ids)
        rows = rows.filter(batch__account_id__in=ids)
        trades = trades.filter(account_id__in=ids)
    seen = set(trades.exclude(broker_reference="").values_list("account_id", "broker_reference"))
    for row in rows:
        event = row.normalized or {}
        ref = event.get("reference")
        key = (row.batch.account_id, ref)
        if (
            event.get("kind") != "TRADE"
            or event.get("operation") not in ("BUY", "SELL")
            or not ref
            or key in seen
        ):
            continue
        if not all(
            event.get(field) is not None
            for field in (
                "ticker",
                "operation",
                "trade_date",
                "executed_at",
                "quantity",
                "price",
                "fees",
                "currency",
            )
        ):
            continue
        seen.add(key)
        yield row, event
