"""Perfil de la cartera: país, tamaño, valor, crecimiento e impulso. Datos ficticios."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from modules.accounts.models import InvestmentAccount
from modules.fundamentals.services import import_financials
from modules.instruments.known import country_of
from modules.instruments.models import Instrument, InstrumentIdentifier
from modules.portfolio.services import record_buy
from modules.pricing.history_models import DailyClose
from modules.pricing.services import record_price

from .profile import profile, size_of

NOW = datetime.now(UTC)
TODAY = date.today()


@pytest.fixture
def account(db):
    user = get_user_model().objects.create_user("ana", password="x")
    return InvestmentAccount.objects.create(owner=user, name="GBM", broker="GBM_USA")


def hold(account, ticker, quantity=1, price=100, asset_class="STOCK"):
    ins = Instrument.objects.create(asset_class=asset_class, name=ticker, currency="USD")
    InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value=ticker)
    record_price(ins, D(price), "MANUAL", NOW)
    record_buy(
        account=account, instrument=ins, quantity=D(quantity), price=D(price),
        executed_at=datetime(2026, 1, 5, tzinfo=UTC),
    )  # fmt: skip
    return ins


def results(ticker, income, revenue=1000, before=800, shares=100):
    """Dos ejercicios; con precio 100 y 100 acciones, la empresa vale 10,000."""
    year = TODAY.year - 1
    import_financials(
        [
            {"ticker": ticker, "currency": "USD", "fiscal_year": y, "period_end": f"{y}-12-31",
             "revenue": str(r), "net_income": str(income), "shares_outstanding": str(shares)}
            for y, r in ((year, revenue), (year - 1, before))
        ],
        source="CSV",
    )  # fmt: skip


def closes(ins, first, last, days=420):
    """Precio `first` hasta hace seis meses y `last` después."""
    DailyClose.objects.bulk_create(
        DailyClose(instrument=ins, date=TODAY - timedelta(days=i), currency="USD", provider="PRUEBA",
                   close=D(first if i > 180 else last), adj_close=D(first if i > 180 else last))
        for i in range(days)
    )  # fmt: skip


def test_las_perdidas_restan_en_el_pe_de_la_cartera(account):
    """10,000 / 1,000 = P/E 10; la otra pierde 500. Juntas ganan 5 por cada 200 invertidos: P/E 40, no 10."""
    hold(account, "AAA")
    hold(account, "BBB")
    results("AAA", 1000)
    results("BBB", -500)
    d = profile(account.owner)
    assert d["pe"]["value"].quantize(D("0.01")) == D("40.00")
    assert d["ps"]["value"].quantize(D("0.01")) == D("10.00")
    assert d["growth"]["value"] == D("0.25")
    assert [r["loss"] for r in d["rows"]] == [False, True]


def test_si_en_conjunto_pierden_no_hay_pe(account):
    hold(account, "AAA")
    results("AAA", -500)
    d = profile(account.owner)
    assert d["pe"]["value"] is None and d["pe"]["negative"]


def test_con_datos_de_pocas_emisoras_no_se_da_un_promedio(account):
    hold(account, "AAA")
    hold(account, "BBB")
    results("AAA", 1000)
    d = profile(account.owner)
    assert d["pe"]["value"] is None and not d["pe"]["negative"]
    assert d["pe"]["coverage"] == D("0.5") and d["pe"]["missing"] == ["BBB"]


def test_dice_que_emisora_mueve_mas_el_promedio(account):
    hold(account, "AAA", quantity=3)
    hold(account, "BBB")
    results("AAA", 1000, revenue=880)
    results("BBB", 1000, revenue=4000)
    growth = profile(account.owner)["growth"]
    assert growth["value"] == D("1.075")  # 0.75 × 10 % + 0.25 × 400 %
    assert growth["top"] == {"ticker": "BBB", "points": D(1)}


def test_impulso_de_doce_meses_a_uno_frente_al_fondo(account):
    closes(hold(account, "AAA"), 100, 150)
    voo = Instrument.objects.create(asset_class="ETF", name="VOO", currency="USD")
    InstrumentIdentifier.objects.create(instrument=voo, kind="TICKER", value="VOO")
    closes(voo, 100, 110)
    d = profile(account.owner)["momentum"]
    assert d["value"].quantize(D("0.0001")) == D("0.5")
    assert D(d["index_value"]).quantize(D("0.0001")) == D("0.1") and d["index"] == "VOO"
    assert (TODAY - d["to"]).days in range(27, 33)


def test_sin_un_ano_de_cierres_no_hay_impulso(account):
    closes(hold(account, "AAA"), 100, 150, days=200)
    d = profile(account.owner)["momentum"]
    assert d["value"] is None and d["missing"] == ["AAA"]


def test_pais_y_tamano_suman_toda_la_cartera(account):
    hold(account, "TSM", asset_class="ADR")
    hold(account, "NVDA", quantity=2)
    hold(account, "VOO", asset_class="ETF")
    hold(account, "ZZZ")
    results("NVDA", 1000, shares=3_000_000_000)
    d = profile(account.owner)
    assert {k: v["weight"] for k, v in d["by_country"].items()} == {
        "Estados Unidos": D("0.4"), "Fondos y metales": D("0.2"), "Sin dato": D("0.2"), "Taiwán": D("0.2"),
    }  # fmt: skip
    assert d["by_size"]["Muy grandes"]["tickers"] == ["NVDA"]
    for groups in (d["by_country"], d["by_size"]):
        assert sum(g["weight"] for g in groups.values()) == 1


def test_solidez_de_cada_empresa(account):
    """La deuda sale del último ejercicio; quien debe sin generar ganancia y los bancos se dicen aparte."""
    for ticker in ("AAA", "BBB", "CCC", "BNK"):
        hold(account, ticker)
    Instrument.objects.filter(name="BNK").update(sector_kind="bank")
    base = {"currency": "USD", "fiscal_year": TODAY.year - 1, "period_end": f"{TODAY.year - 1}-12-31", "revenue": "1000",
            "net_income": "100", "operating_income": "200", "cash": "100", "current_assets": "300", "current_liabilities": "200"}  # fmt: skip
    import_financials(
        [
            {**base, "ticker": "AAA", "total_debt": "700", "ebitda": "300"},
            {**base, "ticker": "BBB", "total_debt": "700", "ebitda": "-10"},
            {**base, "ticker": "BNK", "total_debt": "700", "ebitda": "300"},
        ],
        source="CSV",
    )
    rows = {r["ticker"]: r for r in profile(account.owner)["rows"]}
    a, b, c, bank = (rows[t] for t in ("AAA", "BBB", "CCC", "BNK"))
    assert (a["debt_years"], a["current_ratio"], a["operating_margin"]) == (D(2), D("1.5"), D("0.2"))
    assert b["debt_years"] is None and b["debt_uncovered"] and not a["debt_uncovered"]
    assert c["debt_years"] is c["roic"] is None and not c["debt_uncovered"] and not c["bank"]
    assert bank["bank"] and bank["debt_years"] is None and not bank["debt_uncovered"]


def test_tamanos_y_paises():
    billion = 10**9
    assert [size_of(D(n) * billion) for n in (200, 199, 10, 2, 1)] == [
        "Muy grandes", "Grandes", "Grandes", "Medianas", "Pequeñas",
    ]  # fmt: skip
    assert size_of(None) == "Sin dato"
    assert country_of("sap") == "Alemania" and country_of("KO") == "Estados Unidos"
    assert country_of("NOEXISTE") is None


def test_toda_emisora_del_catalogo_agrupada_tiene_un_solo_pais():
    from modules.instruments.known import ABROAD, OTHER_US

    assert not set(ABROAD) & OTHER_US


def test_la_api_exige_sesion_y_responde_sin_posiciones(account):
    api = APIClient()
    assert api.get("/api/v1/portfolio/profile").status_code in (401, 403)
    api.force_authenticate(account.owner)
    assert api.get("/api/v1/portfolio/profile").json()["evaluable"] is False


def test_la_politica_guarda_plazo_revision_y_restricciones(account):
    api = APIClient()
    api.force_authenticate(account.owner)
    url = "/api/v1/portfolio/policies"
    good = {"horizon_years": "10", "review_months": "6", "restrictions": " Sin tabacaleras "}
    saved = api.post(url, good, format="json")
    assert saved.status_code == 201
    assert (saved.json()["review_months"], saved.json()["restrictions"]) == (6, "Sin tabacaleras")
    for bad in (
        {"review_months": 0}, {"review_months": 25}, {"review_months": "²"},
        {"horizon_years": "x"}, {"restrictions": "x" * 501},
    ):  # fmt: skip
        assert api.post(url, bad, format="json").status_code == 400, bad
