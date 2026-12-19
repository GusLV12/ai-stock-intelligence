from datetime import UTC, datetime
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from rest_framework.test import APIClient

from modules.accounts.models import InvestmentAccount
from modules.instruments.models import Instrument, InstrumentIdentifier
from modules.portfolio.models import Transaction
from modules.portfolio.services import record_buy

from .models import PositionSnapshot, SnapshotLine
from .pending import pending_buys, pending_sales


@pytest.mark.django_db
def test_deteccion_de_ausencias_y_reducciones_sin_ventas():
    user = get_user_model().objects.create_user("ana")
    acc = InvestmentAccount.objects.create(owner=user, name="GBM", broker="GBM_USA")
    for day, items in [(1, {"AAA": "5", "BBB": "4"}), (2, {"AAA": "2", "CCC": "1"})]:
        snapshot = PositionSnapshot.objects.create(
            account=acc, file_sha256=str(day) * 64, as_of=datetime(2026, 1, day, tzinfo=UTC)
        )
        for ticker, quantity in items.items():
            SnapshotLine.objects.create(snapshot=snapshot, ticker=ticker, quantity=Decimal(quantity), raw=[])
    pending = pending_sales(acc)
    assert [(p["ticker"], p["kind"], Decimal(p["quantity"])) for p in pending] == [
        ("AAA", "parcial", Decimal(3)),
        ("BBB", "total", Decimal(4)),
    ]
    assert not Transaction.objects.exists()
    client = APIClient()
    client.force_authenticate(user)
    assert (
        len(client.get(f"/api/v1/imports/pending-sales?account={acc.id}").json()["pending"]) == 3
    )  # incluye CCC como compra nueva
    client.force_authenticate(get_user_model().objects.create_user("otra"))
    assert client.get(f"/api/v1/imports/pending-sales?account={acc.id}").status_code == 400


@pytest.mark.django_db
def test_no_se_pueden_guardar_dos_reportes_con_la_misma_fecha():
    user = get_user_model().objects.create_user("ana")
    acc = InvestmentAccount.objects.create(owner=user, name="GBM", broker="GBM_USA")
    when = datetime(2026, 1, 1, tzinfo=UTC)
    snap = PositionSnapshot.objects.create(account=acc, file_sha256="0" * 64, as_of=when)
    SnapshotLine.objects.create(snapshot=snap, ticker="AAA", quantity=Decimal(2), raw=[])
    with pytest.raises(IntegrityError), transaction.atomic():
        PositionSnapshot.objects.create(account=acc, file_sha256="1" * 64, as_of=when)
    assert pending_sales(acc) == []


@pytest.mark.django_db
def test_las_alzas_entre_reportes_se_marcan_hasta_registrar_la_compra():
    user = get_user_model().objects.create_user("ana")
    acc = InvestmentAccount.objects.create(owner=user, name="GBM", broker="GBM_USA")
    for day, items in [(1, {"AAA": "1"}), (5, {"AAA": "3", "BBB": "2"})]:
        snapshot = PositionSnapshot.objects.create(
            account=acc, file_sha256=str(day) * 64, as_of=datetime(2026, 1, day, 21, tzinfo=UTC)
        )
        for ticker, quantity in items.items():
            SnapshotLine.objects.create(snapshot=snapshot, ticker=ticker, quantity=Decimal(quantity), raw=[])
    found = [(p["ticker"], p["kind"], p["status"]) for p in pending_buys(acc)]
    assert found == [("AAA", "aumento", "pendiente_revision"), ("BBB", "nueva", "pendiente_revision")]

    ins = Instrument.objects.create(asset_class="STOCK", name="AAA", quantity_scale=8)
    InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value="AAA")
    record_buy(account=acc, instrument=ins, quantity=Decimal(2), price=Decimal(10),
               executed_at=datetime(2026, 1, 3, 15, tzinfo=UTC))  # fmt: skip
    assert [p["status"] for p in pending_buys(acc)] == ["registrada", "pendiente_revision"]
    assert pending_sales(acc) == []
