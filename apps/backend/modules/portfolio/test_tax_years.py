"""Todos los ejercicios juntos: cifras hechas a mano, sin red."""

from datetime import UTC, date, datetime
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from django.db.models import ProtectedError
from rest_framework.test import APIClient

from modules.accounts.models import InvestmentAccount
from modules.instruments.models import Instrument, InstrumentIdentifier
from modules.portfolio.models import CashEvent
from modules.portfolio.services import record_buy, record_sell, reverse_transaction
from modules.portfolio.tax_year_models import TaxYearRecord
from modules.portfolio.tax_years import _carry, changed_years, mark, tax_years, undeclared_year
from modules.pricing.models import PriceIndex
from modules.pricing.services import record_fx

TODAY = date(2026, 6, 10)


def at(year, month, day):
    return datetime(year, month, day, 18, tzinfo=UTC)


@pytest.fixture
def account(db):
    user = get_user_model().objects.create_user("ejercicios")
    for y in (2024, 2025, 2026):  # sin inflación ni cambio del dólar: la cuenta se hace de cabeza
        for month, days in ((3, (10, 11, 12, 13)), (6, (5, 6, 7, 8, 9))):
            for day in days:
                record_fx("USD", "MXN", D(10), "BANXICO_FIX", at(y, month, day))
        for month in (2, 3, 5, 6):
            PriceIndex.objects.create(month=date(y, month, 1), value=D(100), provider="T")
    return InvestmentAccount.objects.create(owner=user, name="GBM", broker="GBM_USA")


def stock(ticker, asset_class="STOCK"):
    ins = Instrument.objects.create(asset_class=asset_class, name=ticker, quantity_scale=8)
    InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value=ticker)
    return ins


def trade(account, ins, year, bought, sold):
    """Una acción comprada en marzo y vendida en junio: el resultado es la diferencia por 10 pesos."""
    record_buy(account=account, instrument=ins, quantity=D(1), price=D(bought), executed_at=at(year, 3, 13))
    return record_sell(
        account=account, instrument=ins, quantity=D(1), price=D(sold), executed_at=at(year, 6, 9)
    )


def test_cada_anio_con_sus_acciones_fondos_y_dividendos(account):
    aaa, fund = stock("AAA"), stock("FND", "ETF")
    trade(account, aaa, 2024, 100, 60)  # −400
    trade(account, aaa, 2025, 100, 110)  # +100
    trade(account, aaa, 2026, 100, 150)  # +500
    trade(account, fund, 2025, 100, 70)  # −300, aparte
    CashEvent.objects.create(
        account=account, instrument=aaa, kind="DIVIDEND", amount=D(5), currency="USD", occurred_at=at(2025, 6, 9)
    )  # fmt: skip
    out = tax_years(account.owner, TODAY)
    assert [(r["year"], r["shares_mxn"], r["funds_mxn"], r["dividends_mxn"]) for r in out["rows"]] == [
        (2024, D("-400.00"), 0, 0),
        (2025, D("100.00"), D("-300.00"), D("50.00")),
        (2026, D("500.00"), 0, 0),
    ]
    # La pérdida de 2024 borra la ganancia de 2025 y lo que sobra, 300, baja la de 2026. La del fondo no se usa.
    assert [(r["used_mxn"], r["after_mxn"]) for r in out["rows"]] == [(0, -400), (100, 0), (300, 200)]
    assert out["rows"][1]["left"] == [{"year": 2024, "mxn": D(300), "until": 2034}] and out["left"] == []
    assert [r["current"] for r in out["rows"]] == [False, False, True]


def carry(*results):
    rows = [{"year": y, "shares_mxn": None if v is None else D(v)} for y, v in results]
    _carry(rows)
    return rows


def test_las_perdidas_duran_diez_anios_y_se_usan_en_orden():
    rows = carry((2010, -100), (2015, -50), (2020, 30), (2021, 40))
    assert (rows[2]["used_mxn"], rows[2]["left"][0]) == (30, {"year": 2010, "mxn": 70, "until": 2020})
    assert rows[3]["used_mxn"] == 40  # en 2021 la de 2010 ya venció: usa la de 2015
    assert rows[3]["left"] == [{"year": 2015, "mxn": 10, "until": 2025}]


def test_un_anio_sin_dato_deja_sin_evaluar_los_siguientes():
    rows = carry((2023, -100), (2024, None), (2025, 80))
    assert rows[0]["left"] and [r["after_mxn"] for r in rows[1:]] == [None, None]
    assert rows[2]["left"] is None


def test_un_anio_sin_tipo_de_cambio_no_inventa_cifra(account):
    aaa = stock("AAA")
    record_buy(account=account, instrument=aaa, quantity=D(1), price=D(9), executed_at=at(2025, 3, 13))
    record_sell(account=account, instrument=aaa, quantity=D(1), price=D(9), executed_at=at(2025, 9, 9))
    row = tax_years(account.owner, TODAY)["rows"][0]
    assert row["shares"] == 1 and row["shares_mxn"] is None
    with pytest.raises(Exception, match="falta un tipo de cambio"):
        mark(account.owner, 2025, True, TODAY)


def test_un_anio_declarado_avisa_si_sus_cifras_cambian(account):
    aaa, user = stock("AAA"), account.owner
    trade(account, aaa, 2025, 100, 110)
    assert changed_years(user, TODAY) == [] and undeclared_year(user, TODAY) == 2025
    mark(user, 2025, True, TODAY)
    mark(user, 2025, True, TODAY)  # repetirlo no añade otra fila
    assert TaxYearRecord.objects.count() == 1
    assert changed_years(user, TODAY) == [] and undeclared_year(user, TODAY) is None
    extra = trade(account, stock("BBB"), 2025, 100, 90)
    assert [c for r in changed_years(user, TODAY) for c in r["changes"]] == [
        {"figure": "shares_mxn", "was": D("100.00"), "now": D("0.00")}
    ]
    reverse_transaction(extra)
    assert changed_years(user, TODAY) == []  # vuelve a coincidir
    mark(user, 2025, False, TODAY)
    assert undeclared_year(user, TODAY) == 2025 and TaxYearRecord.objects.count() == 2


def test_un_anio_declarado_que_se_queda_sin_movimientos_tambien_avisa(account):
    aaa, user = stock("AAA"), account.owner
    sale = trade(account, aaa, 2025, 100, 110)
    mark(user, 2025, True, TODAY)
    reverse_transaction(sale)
    assert changed_years(user, TODAY)[0]["changes"][0]["now"] == 0


def test_el_registro_no_se_modifica_ni_se_borra(account):
    record = TaxYearRecord.objects.create(user=account.owner, year=2025, declared=False)
    for change in (record.save, record.delete):
        with pytest.raises(ProtectedError):
            change()


def test_la_api_valida_y_es_de_cada_usuario(account):
    trade(account, stock("AAA"), 2025, 100, 110)
    client = APIClient()
    client.force_authenticate(account.owner)
    url = "/api/v1/tax/years/{}/declared"
    for year, body in ((2025, {}), (2025, {"declared": "sí"}), (2025, [1]), (2023, {"declared": True}), (2025, {"declared": False})):  # fmt: skip
        assert client.post(url.format(year), body, format="json").status_code == 400, (year, body)
    r = client.post(url.format(2025), {"declared": True}, format="json")
    assert r.status_code == 200 and r.json()["rows"][0]["shares_mxn"] == "100.00"
    assert r.json()["rows"][0]["declared_at"]
    other = APIClient()
    other.force_authenticate(get_user_model().objects.create_user("otra"))
    assert other.get("/api/v1/tax/years").json() == {"rows": [], "left": []}
    assert other.post(url.format(2025), {"declared": True}, format="json").status_code == 400


def test_el_anio_en_curso_no_se_puede_declarar(account):
    trade(account, stock("AAA"), 2026, 100, 110)
    with pytest.raises(Exception, match="todavía no termina"):
        mark(account.owner, 2026, True, TODAY)
