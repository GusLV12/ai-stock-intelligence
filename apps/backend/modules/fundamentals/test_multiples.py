"""Múltiplos: datos ficticios, sin red."""

from datetime import UTC, date, datetime
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from modules.accounts.models import InvestmentAccount
from modules.fundamentals.multiples import for_instrument, ratios
from modules.fundamentals.sec import annual_rows
from modules.fundamentals.services import import_financials
from modules.instruments.models import Instrument, InstrumentIdentifier
from modules.portfolio.services import record_buy
from modules.pricing.services import record_price

DATA = {"revenue": D(1000), "net_income": D(100), "equity": D(500), "ebitda": D(200), "cfo": D(150), "capex": D(30),
        "total_debt": D(300), "cash": D(80), "shares_outstanding": D(50)}  # fmt: skip


def test_cada_multiplo_con_cifras_redondas():
    r = ratios(D(40), DATA)  # valor de mercado 2000; EV 2220; flujo libre 120
    assert (r["market_cap"], r["pe"], r["ps"], r["p_b"]) == (D(2000), D(20), D(2), D(4))
    assert (r["p_fcf"], r["ev_ebitda"], r["net_debt_ebitda"]) == (D("16.67"), D("11.10"), D("1.10"))
    assert (r["net_margin"], r["roe"]) == (D(10), D(20))


def test_el_roe_usa_el_capital_promedio():
    # Cifras anuales publicadas de Apple 2025 (millones): 112,010 sobre el promedio de 73,733 y 56,950.
    r = ratios(D(1), {"net_income": D(112010), "equity": D(73733), "equity_prev": D(56950)})
    assert r["roe"] == D("171.42")


def test_perdidas_o_datos_ausentes_no_dan_multiplo():
    r = ratios(D(40), {**DATA, "net_income": D(-5), "equity": D(-1), "total_debt": None})
    assert r["pe"] is None and r["p_b"] is None and r["roe"] is None and r["ev_ebitda"] is None
    assert r["net_margin"] == D("-0.50") and r["ps"] == D(2)


@pytest.fixture
def world(db):
    user = get_user_model().objects.create_user("multiplos")
    account = InvestmentAccount.objects.create(owner=user, name="GBM", broker="GBM_USA")
    ins = Instrument.objects.create(asset_class="STOCK", name="AAA", quantity_scale=8)
    InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value="AAA")
    record_buy(
        account=account,
        instrument=ins,
        quantity=D(1),
        price=D(30),
        executed_at=datetime(2026, 3, 2, tzinfo=UTC),
    )
    record_price(
        instrument=ins,
        price=D(40),
        currency="USD",
        provider="T",
        observed_at=datetime(2026, 6, 1, tzinfo=UTC),
    )
    return user, ins


def test_la_sec_trae_el_capital_contable(world):
    def fact(val, start=None):
        entry = {"form": "10-K", "end": "2025-12-31", "filed": "2026-02-01", "val": val}
        return {"units": {"USD": [{**entry, **({"start": start} if start else {})}]}}

    payload = {
        "facts": {"us-gaap": {"NetIncomeLoss": fact(100, "2025-01-01"), "StockholdersEquity": fact(500)}}
    }
    assert annual_rows("AAA", payload)[0]["equity"] == "500"


def test_la_api_da_los_multiplos_de_lo_que_tienes(world):
    user, ins = world
    assert for_instrument(ins, "AAA")["reason"] == "Sin estados financieros cargados."
    import_financials([{"ticker": "AAA", "fiscal_year": 2025, "period_end": date(2025, 12, 31).isoformat(),
                        **{k: str(v) for k, v in DATA.items()}}])  # fmt: skip
    url = "/api/v1/fundamentals/multiples"
    assert APIClient().get(url).status_code in (401, 403)
    client = APIClient()
    client.force_authenticate(user)
    row = client.get(url).json()[0]
    assert (row["ticker"], row["pe"], row["stale"], row["fiscal_year"]) == ("AAA", "20.00", False, 2025)


def test_sin_contacto_no_se_consulta_la_sec(world, monkeypatch):
    monkeypatch.delenv("SEC_CONTACT", raising=False)
    client = APIClient()
    client.force_authenticate(world[0])
    assert (
        "SEC_CONTACT"
        in client.post("/api/v1/fundamentals/multiples/refresh", {}, format="json").json()["reason"]
    )


def test_en_un_adr_las_acciones_se_convierten_y_sin_razon_no_se_inventa():
    # cada ADR son 5 acciones ordinarias: 50 ordinarias = 10 ADR; a 40 por ADR el valor de mercado es 400
    r = ratios(D(40), {**DATA, "adr_ratio": D(5)}, is_adr=True)
    assert (r["market_cap"], r["pe"], r["p_b"]) == (D(400), D(4), D("0.80"))
    sin = ratios(D(40), DATA, is_adr=True)
    assert all(sin[k] is None for k in ("market_cap", "pe", "ps", "p_fcf", "p_b", "ev_ebitda"))
    assert sin["net_margin"] == D(10) and sin["roe"] == D(20)
