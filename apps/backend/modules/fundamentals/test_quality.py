"""Calidad del negocio. Datos ficticios."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D

import pytest

from modules.instruments.models import Instrument, InstrumentIdentifier
from modules.pricing.services import record_price
from modules.technical.models import TechnicalClose

from .models import FinancialYear
from .quality import measures
from .statements import history

NOW = datetime.now(UTC)
LAST = date.today().year - 1
BASE = {
    "revenue": 1000, "gross_profit": 400, "operating_income": 200, "net_income": 100, "cfo": 150, "capex": 50,
    "total_assets": 2000, "equity": 700, "total_debt": 400, "cash": 100, "shares_outstanding": 100,
}  # fmt: skip


def stock(ticker, price="50", **kwargs):
    ins = Instrument.objects.create(asset_class="STOCK", name=ticker, currency="USD", **kwargs)
    InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value=ticker)
    if price:
        record_price(ins, D(price), "MANUAL", NOW)
    return ins


def year(ins, fiscal_year=LAST, **changes):
    data = {k: v if v is None else D(v) for k, v in {**BASE, **changes}.items() if k not in EXTRA}
    extra = {k: v for k, v in changes.items() if k in EXTRA}
    return FinancialYear.objects.create(
        instrument=ins, fiscal_year=fiscal_year, period_end=date(fiscal_year, 12, 31), **{"source": "CSV", **extra, **data}
    )  # fmt: skip


EXTRA = ("source", "currency", "published_at")


def test_medidas_de_un_ejercicio(db):
    ins = stock("AAA")
    before = year(ins, LAST - 1, equity=500, shares_outstanding=80)  # capital invertido 800; el actual, 1,000
    m = measures(year(ins), before)
    assert m["roic"] == D(200) * D("0.79") / 900
    assert (m["gross_margin"], m["operating_margin"]) == (D("0.4"), D("0.2"))
    assert m["cash_conversion"] == D("1.5") and m["dilution"] == D("0.25")


def test_sin_un_dato_la_medida_queda_vacia_y_no_en_cero(db):
    ins = stock("AAA")
    m = measures(year(ins, equity=None, operating_income=None, net_income=-5), None)
    assert m["roic"] is m["operating_margin"] is m["cash_conversion"] is m["dilution"] is None


def test_una_perdida_no_recibe_descuento_de_impuestos(db):
    assert measures(year(stock("AAA"), operating_income=-100), None)["roic"] == D("-0.1")


@pytest.mark.parametrize("cash", [1000, 1100, 5000])  # invertido: 100, 0 y negativo, con activos de 2,000
def test_con_casi_nada_invertido_no_hay_roic(db, cash):
    assert measures(year(stock("AAA"), cash=cash), None)["roic"] is None


def test_un_banco_solo_tiene_dilucion(db):
    ins = stock("BNK", sector_kind="bank")
    m = measures(year(ins), year(ins, LAST - 1), bank=True)
    assert [k for k, v in m.items() if v is not None] == ["dilution"]


def test_no_compara_anos_salteados_ni_otra_moneda(db):
    ins = stock("AAA")
    now = year(ins)
    assert measures(now, year(ins, LAST - 2))["dilution"] is None
    assert measures(now, year(ins, LAST - 1, currency="EUR"))["dilution"] is None


def test_historial_sin_estados_y_con_mas_de_cinco(db):
    ins = stock("AAA")
    assert history(ins) == []  # un fondo no tiene estados: la ficha debe abrir igual
    for i in range(6):
        year(ins, LAST - i)
    rows = history(ins)
    assert [r["fiscal_year"] for r in rows] == [LAST - i for i in range(5)]
    assert rows[-1]["dilution"] == 0  # el quinto sí se compara con el sexto


def test_un_split_no_es_dilucion(db):
    """2 a 1 entre las dos publicaciones: 100 acciones pasan a 200, más 10 emitidas."""
    ins = stock("AAA")
    split = date(LAST, 6, 1)
    for i in range(-3, 3):
        close = 100 if i < 0 else 50
        TechnicalClose.objects.create(
            instrument=ins, date=split + timedelta(days=i), close=D(close), adj_close=D(50), currency="USD", provider="P"
        )  # fmt: skip
    before = year(ins, LAST - 1, published_at=date(LAST, 2, 1))
    now = year(ins, published_at=date(LAST + 1, 2, 1), shares_outstanding=210)
    assert measures(now, before)["dilution"] == D("0.05")
