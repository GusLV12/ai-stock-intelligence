"""Qué regla sigue cada emisora, y que las cifras fiscales la respeten. Datos ficticios."""

from datetime import UTC, date, datetime
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from django.db.models import ProtectedError
from rest_framework.test import APIClient

from modules.accounts.models import InvestmentAccount
from modules.instruments.models import Instrument, InstrumentIdentifier
from modules.portfolio.services import record_buy, record_sell
from modules.portfolio.tax_class_models import TaxClass
from modules.portfolio.tax_years import tax_years
from modules.portfolio.year_end import year_end
from modules.pricing.models import PriceIndex
from modules.pricing.services import record_fx, record_price

TODAY = date(2026, 6, 10)
URL = "/api/v1/tax/classes"


def at(month, day):
    return datetime(2026, month, day, 18, tzinfo=UTC)


@pytest.fixture
def book(db):
    """AAA gana 1,000 pesos; el fondo pierde 400 y queda otro título que perdería 300 si se vendiera hoy."""
    user = get_user_model().objects.create_user("reglas")
    account = InvestmentAccount.objects.create(owner=user, name="GBM", broker="GBM_USA")
    for month, days in ((3, (10, 11, 12)), (6, (5, 8, 9))):
        for day in days:
            record_fx("USD", "MXN", D(10), "BANXICO_FIX", at(month, day))
    for month in (2, 3, 5):
        PriceIndex.objects.create(month=date(2026, month, 1), value=D(100), provider="T")
    out = {"user": user}
    for ticker, kind, bought, sold in (("AAA", "STOCK", 100, 200), ("FND", "ETF", 100, 60), ("ADR", "ADR", 100, 100)):  # fmt: skip
        ins = Instrument.objects.create(asset_class=kind, name=ticker, quantity_scale=8)
        InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value=ticker)
        record_price(ins, D(70 if ticker == "FND" else 100), "T", at(6, 9))
        record_buy(account=account, instrument=ins, quantity=D(2), price=D(bought), executed_at=at(3, 13))
        record_sell(account=account, instrument=ins, quantity=D(1), price=D(sold), executed_at=at(6, 9))
        out[ticker] = ins.id
    client = APIClient()
    client.force_authenticate(user)
    return out | {"client": client}


def choose(book, ticker, rule):
    return book["client"].post(URL, {"instrument": book[ticker], "rule": rule}, format="json")


def figures(book):
    row = tax_years(book["user"], TODAY)["rows"][0]
    end = year_end(book["user"], TODAY)
    return row["shares_mxn"], row["funds_mxn"], end["sold"]["shares_mxn"], end["losing"]["losses_mxn"]


def test_sin_marcar_los_fondos_van_aparte_y_nada_esta_confirmado(book):
    rows = book["client"].get(URL).json()["rows"]
    assert [(r["ticker"], r["rule"], r["rule_confirmed"]) for r in rows] == [
        ("ADR", "SHARES", False), ("FND", "OTHER", False), ("AAA", "SHARES", False),
    ]  # fmt: skip
    assert figures(book) == (1000, -400, 1000, 0)


def test_marcar_un_fondo_como_accion_cambia_todas_las_cifras_y_se_puede_deshacer(book):
    assert choose(book, "FND", "SHARES").status_code == 200
    assert figures(book) == (600, 0, 600, -300)
    choose(book, "FND", "SHARES")  # repetirlo no añade otra fila
    assert TaxClass.objects.count() == 1
    rows = choose(book, "FND", "PENDING").json()["rows"]
    assert [r["rule_confirmed"] for r in rows if r["ticker"] == "FND"] == [False]
    assert figures(book) == (1000, -400, 1000, 0) and TaxClass.objects.count() == 2


def test_una_accion_marcada_aparte_deja_de_contar(book):
    choose(book, "AAA", "OTHER")
    assert figures(book)[:2] == (0, 600)


def test_solo_emisoras_y_reglas_validas(book):
    client = book["client"]
    for body in ({}, [1], {"instrument": book["AAA"], "rule": "X"}, {"instrument": 999, "rule": "OTHER"}, {"instrument": book["AAA"]}):  # fmt: skip
        assert client.post(URL, body, format="json").status_code == 400, body
    other = APIClient()
    other.force_authenticate(get_user_model().objects.create_user("otra"))
    assert other.get(URL).json() == {"rows": []}
    assert other.post(URL, {"instrument": book["AAA"], "rule": "OTHER"}, format="json").status_code == 400


def test_la_clasificacion_no_se_modifica_ni_se_borra(book):
    choose(book, "FND", "SHARES")
    record = TaxClass.objects.get()
    for change in (record.save, record.delete):
        with pytest.raises(ProtectedError):
            change()
