"""El precio y los títulos del libro tienen que estar en la misma base cuando hay un split. Datos ficticios."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model

from modules.accounts.models import InvestmentAccount
from modules.instruments.models import Instrument, InstrumentIdentifier
from modules.intelligence.holdings import load_holdings
from modules.portfolio.dashboard import build_dashboard
from modules.portfolio.ledger_price import LedgerPrices
from modules.portfolio.results import stock_results
from modules.portfolio.services import record_buy, record_split
from modules.portfolio.versus_index import versus_index
from modules.portfolio.year_end import year_end
from modules.pricing.history_models import DailyClose
from modules.pricing.services import record_fx, record_price
from modules.technical.models import TechnicalClose

NOW = datetime(2026, 7, 10, 18, tzinfo=UTC)
SPLIT = date(2026, 7, 6)  # primer día en la base nueva
BOUGHT = date(2026, 5, 4)


@pytest.fixture
def world(db, monkeypatch):
    for module in ("versus_index", "stock_benchmark"):
        monkeypatch.setattr(f"modules.portfolio.{module}.timezone.now", lambda: NOW)
    user = get_user_model().objects.create_user("ana", password="x")
    account = InvestmentAccount.objects.create(owner=user, name="Otra", broker="OTHER")
    return user, account, stock("AAA")


def stock(ticker):
    ins = Instrument.objects.create(asset_class="STOCK", name=ticker, quantity_scale=8, currency="USD")
    InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value=ticker)
    return ins


def at(day):
    return datetime(day.year, day.month, day.day, 18, tzinfo=UTC)


def closes(ins, until, *, split=True, model=DailyClose):
    """Como los guarda el proveedor: 100 y ajustado 50 antes del split, 50 y 50 después."""
    day = BOUGHT - timedelta(days=5)
    while day <= until:
        new = day >= SPLIT
        price = 50 if split and new else 100
        adj = 50 if split and until >= SPLIT else 100
        model.objects.create(
            instrument=ins, date=day, close=D(price), adj_close=D(adj), currency="USD", provider="T"
        )
        day += timedelta(days=1)


def buy(account, ins, quantity=10, price=100, day=BOUGHT, **extra):
    return record_buy(
        account=account, instrument=ins, quantity=D(quantity), price=D(price), executed_at=at(day), **extra
    )


def split(account, ins, day=SPLIT, ratio=2):
    return record_split(account=account, instrument=ins, ratio=D(ratio), effective_at=at(day))


def everywhere(user):
    """La ganancia sin vender según cada cálculo que usa el libro. None si no la da."""
    usd = stock_results(user)["USD"]
    row = build_dashboard(user)["positions"][0]
    held = load_holdings(user)["holdings"][0]
    return usd["rows"][0]["unrealized"], row["unrealized_pnl"], held.value


def test_split_registrado_y_precio_anterior_usa_la_base_vieja(world):
    user, account, ins = world
    buy(account, ins)
    closes(ins, date(2026, 7, 3), split=False)
    record_price(ins, D(102), "YAHOO_UNOFFICIAL", at(date(2026, 7, 3)))
    split(account, ins)
    # 20 títulos a 51: sin esto saldrían 20 × 102, mil de más.
    assert everywhere(user) == ("20.00", "20.00", D(1020))
    assert LedgerPrices(user).of(ins).factor == D("0.5")
    record_price(ins, D(52), "YAHOO_UNOFFICIAL", at(date(2026, 7, 6)))
    assert everywhere(user) == ("40.00", "40.00", D(1040))


@pytest.mark.parametrize("model", [DailyClose, TechnicalClose])
def test_split_que_los_cierres_muestran_y_el_libro_no_tiene(world, model):
    user, account, ins = world
    buy(account, ins)
    closes(ins, date(2026, 7, 9), model=model)
    record_price(ins, D(51), "YAHOO_UNOFFICIAL", at(date(2026, 7, 10)))
    usd = stock_results(user)["USD"]
    assert everywhere(user) == (None, None, None)  # antes: 10 × 51 − 1,000 = −490
    assert usd["totals"]["total"] is None and usd["unpriced"] == []
    assert usd["splits"][0]["ticker"] == "AAA" and "06/07/2026" in usd["splits"][0]["reason"]
    split(account, ins)
    assert everywhere(user) == ("20.00", "20.00", D(1020))
    assert stock_results(user)["USD"]["splits"] == []


def test_precio_nuevo_antes_de_que_lleguen_los_cierres(world):
    user, account, ins = world
    buy(account, ins)
    closes(ins, date(2026, 7, 3), split=False)
    record_price(ins, D(51), "YAHOO_UNOFFICIAL", at(date(2026, 7, 6)))
    assert "confirmar" in stock_results(user)["USD"]["splits"][0]["reason"]
    split(account, ins)
    assert everywhere(user) == ("20.00", "20.00", D(1020))


@pytest.mark.parametrize(
    ("price", "provider", "day"),
    [
        (72, "YAHOO_UNOFFICIAL", date(2026, 7, 6)),  # una caída del 28 % es real
        (51, "MANUAL", date(2026, 7, 6)),  # lo escribió el usuario
        (150, "YAHOO_UNOFFICIAL", date(2026, 8, 20)),  # el último cierre es de hace mes y medio
    ],
)
def test_un_movimiento_que_puede_ser_real_no_se_oculta(world, price, provider, day):
    user, account, ins = world
    buy(account, ins)
    closes(ins, date(2026, 7, 3), split=False)
    record_price(ins, D(price), provider, at(day))
    assert everywhere(user)[0] == f"{(price - 100) * 10}.00"


def test_lo_comprado_despues_del_split_no_se_toca(world):
    user, account, ins = world
    closes(ins, date(2026, 7, 9))
    buy(account, ins, 10, 50, SPLIT)
    record_price(ins, D(51), "YAHOO_UNOFFICIAL", at(date(2026, 7, 10)))
    assert everywhere(user) == ("10.00", "10.00", D(510))


def test_la_fecha_registrada_puede_ir_unos_dias_tarde(world):
    user, account, ins = world
    buy(account, ins)
    closes(ins, date(2026, 7, 7))
    split(account, ins, day=date(2026, 7, 8))
    for day in (date(2026, 7, 7), date(2026, 7, 8)):
        record_price(ins, D(51), "YAHOO_UNOFFICIAL", at(day))
        assert everywhere(user) == ("20.00", "20.00", D(1020))


def test_split_inverso(world):
    user, account, ins = world
    buy(account, ins)
    record_price(ins, D(102), "YAHOO_UNOFFICIAL", at(date(2026, 7, 3)))
    split(account, ins, ratio="0.1")
    assert everywhere(user) == ("20.00", "20.00", D(1020))  # 1 título a 1,020


def test_dos_cuentas_y_el_split_registrado_solo_en_una(world):
    user, account, ins = world
    other = InvestmentAccount.objects.create(owner=user, name="Segunda", broker="OTHER")
    for each in (account, other):
        buy(each, ins)
    record_price(ins, D(102), "YAHOO_UNOFFICIAL", at(date(2026, 7, 3)))
    split(account, ins)
    # Cada cuenta con sus títulos: 20 a 51 y 10 a 102.
    assert stock_results(user)["USD"]["rows"][0]["unrealized"] == "40.00"
    assert "solo en una" in LedgerPrices(user).of(ins).reason


def test_el_cambio_del_dia_va_en_la_base_del_precio(world):
    user, account, ins = world
    buy(account, ins)
    closes(ins, date(2026, 7, 2), split=False)
    record_price(ins, D(102), "YAHOO_UNOFFICIAL", at(date(2026, 7, 3)))
    split(account, ins)
    assert build_dashboard(user)["totals_by_currency"]["USD"]["day"]["change"] == "20.00"


def test_el_cierre_del_anio_dice_que_falta_el_split(world):
    user, account, ins = world
    record_fx("USD", "MXN", D(18), "BANXICO", NOW)
    buy(account, ins)
    closes(ins, date(2026, 7, 9))
    record_price(ins, D(51), "YAHOO_UNOFFICIAL", at(date(2026, 7, 10)))
    row = year_end(user, NOW.date())["rows"][0]
    assert row["result_mxn"] is None and "falta registrar" in row["reason"]
    split(account, ins)
    assert "registrar" not in (year_end(user, NOW.date())["rows"][0]["reason"] or "")


def test_contra_el_indice_no_inventa_una_perdida(world):
    user, account, ins = world
    voo = stock("VOO")
    start = date(2025, 11, 3)
    for i in range((NOW.date() - start).days + 1):
        day = start + timedelta(days=i)
        DailyClose.objects.create(
            instrument=voo, date=day, close=D(100), adj_close=D(100), currency="USD", provider="T"
        )
        DailyClose.objects.create(
            instrument=ins, date=day, close=D(50 if day >= SPLIT else 100), adj_close=D(50), currency="USD",
            provider="T",
        )  # fmt: skip
    buy(account, ins, day=start)
    record_price(ins, D(51), "YAHOO_UNOFFICIAL", at(date(2026, 7, 10)))
    found = versus_index(user)
    assert found["totals"]["versus"] is None
    assert [y["missing"] for y in found["years"]] == [["AAA"], ["AAA"]]
    split(account, ins)
    DailyClose.objects.filter(instrument=ins, date=NOW.date()).update(close=D(51))
    assert [y["own"] for y in versus_index(user)["years"]] == ["0.00", "20.00"]


def test_leer_los_precios_no_crece_con_las_cuentas(world, django_assert_max_num_queries):
    user, account, ins = world
    other = InvestmentAccount.objects.create(owner=user, name="Segunda", broker="OTHER")
    for each in (account, other):
        buy(each, ins)
    record_price(ins, D(102), "MANUAL", NOW)
    with django_assert_max_num_queries(8):
        prices = LedgerPrices(user)
        for each in (account, other):
            prices.of(ins, each.id)
