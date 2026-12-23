"""Enlazar a mano la operación que explica un cambio entre reportes (datos ficticios)."""

from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from modules.portfolio.models import Transaction
from modules.portfolio.services import record_buy, reverse_transaction

from .models import DifferenceLink
from .pending import pending_buys, pending_sales
from .test_pendientes_resueltas import DAY, holding, report, sell
from .test_sync import D1, account  # noqa: F401 - fixture

URL = "/api/v1/imports/difference-links"


def client(user):
    c = APIClient()
    c.force_login(user)
    return c


@pytest.fixture
def late_sale(account):  # noqa: F811
    """La baja sale entre dos reportes, pero la venta quedó fechada una semana después."""
    ins = holding(account)
    report(account, 5, D1)
    report(account, 2, D1 + 3 * DAY)
    sell(account, ins, "3", D1 + 10 * DAY)
    return account, ins, Transaction.objects.get(operation="SELL")


def link(owner, item, tx):
    body = {"account": owner.id, "difference": item["id"], "transaction": getattr(tx, "id", tx)}
    return client(owner.owner).post(URL, body, format="json")


def test_enlazar_resuelve_el_cambio_y_quitarlo_lo_devuelve(late_sale):
    owner, _, tx = late_sale
    (item,) = pending_sales(owner)
    assert item["status"] == "pendiente_revision" and [c["transaction"] for c in item["candidates"]] == [
        tx.id
    ]
    before = list(Transaction.objects.values())
    assert link(owner, item, tx).status_code == 201
    (item,) = pending_sales(owner)
    assert item["status"] == "registrada" and D(item["remaining"]) == 0 and item["candidates"] == []
    assert [x["transaction"] for x in item["links"]] == [tx.id]
    assert client(owner.owner).delete(f"{URL}/{tx.id}").status_code == 204
    assert pending_sales(owner)[0]["status"] == "pendiente_revision"
    assert list(Transaction.objects.values()) == before  # el libro no cambia


def test_un_enlace_parcial_dice_cuanto_falta(account):  # noqa: F811
    ins = holding(account)
    report(account, 5, D1)
    report(account, 2, D1 + 3 * DAY)
    sell(account, ins, "1", D1 + 10 * DAY)
    link(account, pending_sales(account)[0], Transaction.objects.get(operation="SELL"))
    (item,) = pending_sales(account)
    assert item["status"] == "parcial" and D(item["remaining"]) == 2


def test_lo_enlazado_no_explica_tambien_otro_cambio(late_sale):
    owner, _, tx = late_sale
    link(owner, pending_sales(owner)[0], tx)
    report(owner, 5, D1 + 8 * DAY)
    report(owner, 2, D1 + 12 * DAY)  # la venta cae en esta ventana, pero ya se usó
    assert [p["status"] for p in pending_sales(owner)] == ["registrada", "pendiente_revision"]


def test_no_se_ofrece_lo_que_ya_explica_otro_cambio_ni_lo_estimado(late_sale):
    owner, ins, tx = late_sale
    report(owner, 5, D1 + 8 * DAY)
    report(owner, 2, D1 + 12 * DAY)  # aquí la venta concilia sola
    record_buy(account=owner, instrument=ins, quantity=D(1), price=D(9), executed_at=D1 + 20 * DAY)
    sell(owner, ins, "1", D1 + 21 * DAY, origin="SNAPSHOT")
    first, second = pending_sales(owner)
    assert second["status"] == "registrada" and first["candidates"] == []
    r = link(owner, first, tx)
    assert r.status_code == 400 and "ya explica otro" in r.json()["detail"]


def test_una_venta_no_explica_una_compra(late_sale):
    owner, _, tx = late_sale
    report(owner, 4, D1 + 5 * DAY)
    (buy,) = [p for p in pending_buys(owner) if p["ticker"] == "AAA"]
    assert buy["candidates"] and tx.id not in {c["transaction"] for c in buy["candidates"]}
    assert link(owner, buy, tx).status_code == 400


def test_revertir_la_operacion_deja_de_explicar_el_cambio(late_sale):
    owner, _, tx = late_sale
    link(owner, pending_sales(owner)[0], tx)
    reverse_transaction(tx)
    (item,) = pending_sales(owner)
    assert item["status"] == "pendiente_revision" and item["links"] == []


def test_solo_el_duenio_puede_enlazar_o_quitar(late_sale):
    owner, _, tx = late_sale
    (item,) = pending_sales(owner)
    other = client(get_user_model().objects.create_user("otra", password="x"))
    body = {"account": owner.id, "difference": item["id"], "transaction": tx.id}
    assert other.post(URL, body, format="json").status_code == 400
    link(owner, item, tx)
    assert other.delete(f"{URL}/{tx.id}").status_code == 404 and DifferenceLink.objects.count() == 1


@pytest.mark.parametrize("difference,transaction", [("x", 1), (None, None), ("1:2:AAA", "abc"), ([], {})])
def test_datos_invalidos_se_rechazan(late_sale, difference, transaction):
    owner = late_sale[0]
    body = {"account": owner.id, "difference": difference, "transaction": transaction}
    assert client(owner.owner).post(URL, body, format="json").status_code == 400
