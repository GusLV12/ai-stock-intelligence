"""El 10 % adicional de los dividendos extranjeros: cifras hechas a mano, sin red."""

from datetime import UTC, date, datetime
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from modules.accounts.models import InvestmentAccount
from modules.instruments.models import Instrument, InstrumentIdentifier
from modules.portfolio.dividend_tax import dividend_tax
from modules.portfolio.services import record_cash_event
from modules.pricing.services import record_fx

URL = "/api/v1/tax/dividends"
TODAY = date(2026, 6, 10)


def at(year, month, day, hour=18):
    return datetime(year, month, day, hour, tzinfo=UTC)


@pytest.fixture
def account(db):
    user = get_user_model().objects.create_user("dividendos")
    return InvestmentAccount.objects.create(owner=user, name="GBM", broker="GBM_USA")


def stock(ticker, asset_class="STOCK"):
    ins = Instrument.objects.create(asset_class=asset_class, name=ticker, quantity_scale=8)
    InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value=ticker)
    return ins


def pay(account, ins, when, gross, withheld=None, **kw):
    for kind, amount in (("DIVIDEND", gross), ("WITHHOLDING", withheld)):
        if amount:
            record_cash_event(
                account=account, kind=kind, amount=D(amount), instrument=ins, occurred_at=when, **kw
            )


def test_suma_el_mes_sin_la_retencion_y_vence_el_17_del_siguiente(account):
    aaa, fund = stock("AAA"), stock("FND", "ETF")
    # Cobros del 14 de enero (FIX del 12) y del 10 de diciembre (FIX del 8).
    record_fx("USD", "MXN", D(20), "BANXICO_FIX", at(2026, 1, 12))
    record_fx("USD", "MXN", D(18), "BANXICO_FIX", at(2025, 12, 8))
    pay(account, aaa, at(2026, 1, 14), "10", "1")
    pay(account, fund, at(2026, 1, 14, 19), "5")
    pay(account, aaa, at(2025, 12, 10), "10", "1")
    found = dividend_tax(account.owner, TODAY)
    assert [(r["month"], r["net_mxn"], r["tax_mxn"], r["due"]) for r in found["rows"]] == [
        (date(2025, 12, 1), D("162.00"), D("16.20"), date(2026, 1, 17)),
        (date(2026, 1, 1), D("280.00"), D("28.00"), date(2026, 2, 17)),
    ]
    assert (found["before_mxn"], found["current_mxn"], found["total_mxn"]) == (
        D("16.20"),
        D("28.00"),
        D("44.20"),
    )
    assert found["rows"][1]["tickers"] == ["AAA", "FND"] and found["funds"] == ["FND"]
    assert found["next"] is None  # las dos fechas ya pasaron


def test_el_mes_es_el_de_mexico_y_la_fecha_limite_de_hoy_sigue_vigente(account):
    # 1 de junio a las 03:00 UTC: en México todavía es 31 de mayo. FIX del jueves 28.
    record_fx("USD", "MXN", D(20), "BANXICO_FIX", at(2026, 5, 28))
    pay(account, stock("AAA"), at(2026, 6, 1, 3), "10")
    assert dividend_tax(account.owner, date(2026, 6, 17))["next"]["month"] == date(2026, 5, 1)
    assert dividend_tax(account.owner, date(2026, 6, 18))["next"] is None


def test_si_falta_un_tipo_de_cambio_no_hay_total_parcial(account):
    aaa = stock("AAA")
    record_fx("USD", "MXN", D(20), "BANXICO_FIX", at(2026, 1, 12))
    pay(account, aaa, at(2026, 1, 14), "10")
    pay(account, aaa, at(2026, 3, 18), "10")
    found = dividend_tax(account.owner, TODAY)
    assert [r["tax_mxn"] for r in found["rows"]] == [D("20.00"), None]
    assert found["current_mxn"] is None and found["total_mxn"] is None
    assert found["before_mxn"] == 0
    assert len(found["missing_fix"]) == 1


def test_no_cuenta_dividendos_en_pesos_ni_de_otra_persona(account, monkeypatch):
    monkeypatch.delenv("BANXICO_TOKEN", raising=False)
    pay(account, stock("NAC"), at(2026, 1, 14), "10", currency="MXN")
    other = InvestmentAccount.objects.create(
        owner=get_user_model().objects.create_user("otra"), name="GBM", broker="GBM_USA"
    )
    pay(other, stock("AAA"), at(2026, 1, 14), "10")
    client = APIClient()
    assert client.get(URL).status_code in (401, 403)
    client.force_authenticate(account.owner)
    assert client.get(URL).json()["rows"] == []
    client.force_authenticate(other.owner)
    answer = client.post(URL).json()
    assert answer["reason"] == "Falta configurar BANXICO_TOKEN."
    assert answer["rows"][0]["tax_mxn"] is None
