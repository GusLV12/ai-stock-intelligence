"""Probar una venta antes de cerrar el año: cifras hechas a mano, sin red. Datos ficticios."""

from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from modules.portfolio.average_cost import average_cost_year
from modules.portfolio.models import Transaction
from modules.portfolio.sale_plan import sale_plan
from modules.pricing.services import record_fx

from .test_year_end import TODAY, account, at, buy, sell, stock  # noqa: F401  (account es un fixture)

URL = "/api/v1/tax/sale-plan"


@pytest.fixture
def book(account):  # noqa: F811
    """Ya ganó 1,500 pesos con WIN. LOSE: 4 títulos que hoy pierden 580 cada uno (80 × 19 − 2,000 × 1.05)."""
    win, lose, fund = stock("WIN", 200), stock("LOSE", 80), stock("ORO", 50, "ETF")
    buy(account, win, 2, 100)
    sell(account, win, 1, 200)
    buy(account, lose, 4, 100)
    buy(account, fund, 1, 100)
    return {"user": account.owner, "account": account, "WIN": win, "LOSE": lose, "ORO": fund}


def test_vender_una_parte_lleva_su_parte_del_costo(book):
    out = sale_plan(book["user"], {book["LOSE"].id: D(1)}, TODAY)
    (row,) = out["rows"]
    assert (row["value_mxn"], row["fee_mxn"], row["result_mxn"], row["left"]) == (
        D("1520.00"),
        0,
        D("-580.00"),
        3,
    )
    assert (out["before_mxn"], out["after_mxn"], out["tax_change_mxn"]) == (
        D("1500.00"),
        D("920.00"),
        D("-58.00"),
    )


def test_la_perdida_que_sobra_no_baja_mas_el_impuesto(book):
    out = sale_plan(book["user"], {book["LOSE"].id: D(4)}, TODAY)
    assert (out["after_mxn"], out["tax_change_mxn"]) == (D("-820.00"), D("-150.00"))  # solo el 10 % de 1,500


def test_una_ganancia_lo_sube_y_lo_que_va_aparte_no_lo_mueve(book):
    out = sale_plan(book["user"], {book["WIN"].id: D(1), book["ORO"].id: D(1)}, TODAY)
    assert (out["shares_mxn"], out["apart_mxn"]) == (D("1700.00"), D("-1150.00"))  # 50 × 19 − 2,100
    assert (out["after_mxn"], out["tax_change_mxn"]) == (D("3200.00"), D("170.00"))


def test_pedir_de_mas_vende_lo_que_hay_y_lo_dice(book):
    (row,) = sale_plan(book["user"], {book["LOSE"].id: D(9)}, TODAY)["rows"]
    assert (row["quantity"], row["left"], row["capped"]) == (4, 0, True)


def test_coincide_con_la_venta_de_verdad_con_comision(book):
    """Con el dólar de hoy igual al de la venta y la misma comisión, el libro da el mismo resultado."""
    Transaction.objects.filter(operation="BUY", instrument=book["LOSE"]).update(
        fees=D(4)
    )  # 4 de 1,000 operados
    record_fx("USD", "MXN", D(18), "T", at(6, 10))
    out = sale_plan(book["user"], {book["LOSE"].id: D(2)}, TODAY)
    traded = D(200 + 200 + 400 + 100)
    fee = 160 * (D(4) / traded)
    from modules.portfolio.services import record_sell

    record_sell(account=book["account"], instrument=book["LOSE"], quantity=D(2), price=D(80), executed_at=at(6, 10), fees=fee)  # fmt: skip
    sold = next(r for r in average_cost_year(book["user"], 2026)["rows"] if r["ticker"] == "LOSE")
    assert abs(sold["result_mxn"] - out["rows"][0]["result_mxn"]) <= D("0.02")


def test_sin_un_dato_no_hay_total(book):
    buy(book["account"], stock("SINP"), 1, 100)
    from modules.instruments.models import Instrument

    out = sale_plan(
        book["user"], {Instrument.objects.get(name="SINP").id: D(1), book["LOSE"].id: D(1)}, TODAY
    )
    assert out["after_mxn"] is None is out["tax_change_mxn"] and out["value_mxn"] is None
    assert {r["ticker"]: r["reason"] for r in out["rows"]} == {"SINP": "falta el precio", "LOSE": None}


def test_api_valida_y_no_guarda_nada(book):
    client = APIClient()
    assert client.post(URL, {}, format="json").status_code in (401, 403)
    client.force_authenticate(book["user"])
    one = {"instrument": book["LOSE"].id, "quantity": "1"}
    for sales in (None, [], [1], [{**one, "quantity": "0"}], [{**one, "quantity": "x"}], [{**one, "quantity": "NaN"}],
                  [{**one, "instrument": True}], [one, one], [{**one, "instrument": 999}]):  # fmt: skip
        assert client.post(URL, {"sales": sales}, format="json").status_code == 400, sales
    before = Transaction.objects.count()
    body = client.post(URL, {"sales": [one]}, format="json").json()
    assert [r["ticker"] for r in body["rows"]] == ["LOSE"] and body["rows"][0]["quantity"] == "1"
    assert Transaction.objects.count() == before
    other = APIClient()
    other.force_authenticate(get_user_model().objects.create_user("ajeno"))
    assert other.post(URL, {"sales": [one]}, format="json").status_code == 400
