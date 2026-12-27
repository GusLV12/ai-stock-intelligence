"""Calidad del negocio y filtros nuevos del Screener. Datos ficticios."""

import csv
import io
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from modules.instruments.models import Instrument, InstrumentIdentifier
from modules.pricing.history_models import DailyClose
from modules.pricing.models import FxRate
from modules.pricing.services import record_price
from modules.technical.models import TechnicalClose

from .models import FinancialYear
from .quality import measures
from .screener import ScreenError, parse_params, run_screen
from .statements import history

NOW = datetime.now(UTC)
TODAY = date.today()
LAST = TODAY.year - 1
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


@pytest.fixture
def user(db):
    return get_user_model().objects.create_user("ana", password="x")


def only(user, params=None):
    return {r["ticker"]: r for r in run_screen(user, params or {})["rows"]}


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


def test_un_banco_solo_tiene_dilucion_y_utilidad_por_accion(db):
    ins = stock("BNK", sector_kind="bank")
    m = measures(year(ins), year(ins, LAST - 1), bank=True)
    assert [k for k, v in m.items() if v is not None] == ["dilution", "eps_growth"]


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"total_debt": 700, "cash": 100, "ebitda": 300}, D(2)),
        ({"total_debt": 100, "cash": 100, "ebitda": 300}, D(0)),
        ({"total_debt": 100, "cash": 500, "ebitda": -5}, D(0)),  # no debe nada: da igual lo que genere
        ({"total_debt": 700, "cash": 100, "ebitda": -5}, None),
        ({"total_debt": 700, "cash": 100, "ebitda": None}, None),
        ({"total_debt": None, "cash": 100, "ebitda": 300}, None),
    ],
)
def test_anios_de_deuda(db, changes, expected):
    assert measures(year(stock("AAA"), **changes), None)["debt_years"] == expected


def test_razon_corriente(db):
    ins = stock("AAA")
    assert measures(year(ins, current_assets=300, current_liabilities=200), None)["current_ratio"] == D("1.5")
    for bad in (0, None):
        assert measures(year(ins, LAST - 1 - (bad is None), current_assets=300, current_liabilities=bad), None)["current_ratio"] is None  # fmt: skip


def test_crecimiento_por_accion_y_del_flujo_libre(db):
    ins = stock("AAA")
    before = year(
        ins, LAST - 1, net_income=80, cfo=130, shares_outstanding=80
    )  # 1 por acción; flujo libre 80
    m = measures(
        year(ins), before
    )  # 100 entre 100 acciones: gana más, pero lo mismo por acción; flujo libre 100
    assert m["eps_growth"] == 0 and m["fcf_growth"] == D("0.25")
    for bad in (
        {"net_income": -80, "cfo": 40},
        {"net_income": 0, "cfo": 50},
        {"net_income": None, "cfo": None},
    ):
        ins = stock(f"B{bad['cfo']}")
        m = measures(year(ins), year(ins, LAST - 1, **bad))
        assert m["eps_growth"] is m["fcf_growth"] is None  # de perder a ganar no hay porcentaje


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


def test_filtros_de_precio_negocio_y_tamano(user):
    """NVDA: 100 acciones a 50 = 5,000; P/E 50."""
    ins = stock("NVDA")
    year(ins, LAST - 1, cfo=130)
    year(ins, shares_outstanding=102)
    row = only(user)["NVDA"]
    assert D(row["metrics"]["pe"]) == D(51) and D(row["metrics"]["market_cap"]) == D(5100)
    for params, ok in (
        ({"max_pe": "51"}, True), ({"max_pe": "50"}, False),
        ({"min_roic": "0.15"}, True), ({"min_roic": "0.16"}, False),
        ({"max_dilution": "0.02"}, True), ({"max_dilution": "0"}, False),
        ({"min_operating_margin": "0.2"}, True), ({"min_operating_margin": "0.21"}, False),
        ({"min_eps_growth": "-0.02"}, True), ({"min_eps_growth": "0"}, False),
        ({"min_fcf_growth": "0.25"}, True), ({"min_fcf_growth": "0.26"}, False),
        ({"min_market_cap": "5100"}, True), ({"min_market_cap": "5101"}, False),
        ({"sector": "Semiconductores"}, True), ({"sector": "Software"}, False),
        ({"country": "Estados Unidos"}, True), ({"country": "Japón"}, False),
    ):  # fmt: skip
        row = only(user, params)["NVDA"]
        assert row["passed"] is ok and row["missing_data_filters"] == [], params


def test_lo_que_falta_no_aprueba_y_una_perdida_no_es_un_dato_que_falte(user):
    year(stock("ZZZ", price=None), equity=None, operating_income=None)
    year(stock("YYY"), net_income=-10)
    every = {"max_pe": "99", "min_roic": "-1", "max_dilution": "20", "min_market_cap": "0",
             "min_operating_margin": "-1", "min_eps_growth": "-1", "min_fcf_growth": "-1",
             "min_dollar_volume": "0", "sector": "Software", "country": "Japón"}  # fmt: skip
    rows = only(user, every)
    assert set(rows["ZZZ"]["missing_data_filters"]) == set(every) and not rows["ZZZ"]["passed"]
    assert rows["YYY"]["failed_filters"] == ["max_pe"] and rows["YYY"]["metrics"]["loss"] is True


def closes(ins, model, days, volume, end=TODAY):
    model.objects.bulk_create(
        model(instrument=ins, date=end - timedelta(days=i), close=D(10), adj_close=D(10), volume=volume,
              currency="USD", provider="P")
        for i in range(days)
    )  # fmt: skip


def test_volumen_de_las_ultimas_veinte_sesiones(user):
    ins = stock("NVDA")
    year(ins)
    closes(ins, DailyClose, 25, 1, end=TODAY - timedelta(days=5))
    closes(ins, TechnicalClose, 19, 1000)
    assert D(only(user)["NVDA"]["metrics"]["dollar_volume"]) == 10  # la serie reciente aún no tiene veinte
    closes(ins, TechnicalClose, 1, 1000, end=TODAY - timedelta(days=19))
    assert D(only(user)["NVDA"]["metrics"]["dollar_volume"]) == 10_000
    TechnicalClose.objects.filter(date__gt=TODAY - timedelta(days=3)).update(volume=None)
    DailyClose.objects.all().delete()
    assert only(user)["NVDA"]["metrics"]["dollar_volume"] is None  # faltan tres de veinte


def test_un_volumen_viejo_no_cuenta(user):
    ins = stock("NVDA")
    year(ins)
    closes(ins, DailyClose, 20, 1000, end=TODAY - timedelta(days=8))
    assert only(user)["NVDA"]["metrics"]["dollar_volume"] is None


def test_con_fecha_pasada_no_se_usa_el_tipo_de_cambio_de_hoy(user):
    ins = stock("SAP")
    FxRate.objects.create(base="USD", quote="EUR", rate=D("0.5"), provider="P", observed_at=NOW)
    past = NOW - timedelta(days=30)
    record_price(ins, D(50), "MANUAL", past)
    year(ins, LAST - 1, currency="EUR", published_at=date(LAST, 2, 1))
    assert D(only(user)["SAP"]["metrics"]["pe"]) == D(25)
    assert only(user, {"as_of": (TODAY - timedelta(days=20)).isoformat()})["SAP"]["metrics"]["pe"] is None


@pytest.mark.parametrize(
    "bad", [{"sector": "Nada"}, {"country": ["Japón"]}, {"max_pe": "-1"}, {"min_roic": "x"}]
)
def test_opciones_invalidas_se_rechazan(bad):
    with pytest.raises(ScreenError):
        parse_params(bad)


def test_opciones_exportacion_y_corridas_anteriores(user):
    from .screen_models import ScreenRun

    year(stock("NVDA"))
    api = APIClient()
    api.force_authenticate(user)
    url = "/api/v1/screeners/fair-value"
    options = api.get(url).json()
    assert "Semiconductores" in options["sectors"] and "Taiwán" in options["countries"]
    run = api.post(url, {"sector": "Semiconductores"}, format="json").json()

    def exported(pk):
        body = api.get(f"/api/v1/screeners/runs/{pk}?format=csv").content.decode()
        return next(csv.DictReader(io.StringIO(body)))

    row = exported(run["id"])
    assert (row["sector"], row["pais"], D(row["pe"])) == ("Semiconductores", "Estados Unidos", D(50))
    old = ScreenRun.objects.get(pk=run["id"])  # una corrida guardada antes de existir estas medidas
    metrics = {
        k: v for k, v in old.results["rows"][0]["metrics"].items() if k not in ("pe", "sector", "roic")
    }
    old.results["rows"][0]["metrics"] = metrics
    saved = ScreenRun.objects.create(
        user=user, model_version="screener-v1", params={}, coverage={}, results=old.results
    )
    assert exported(saved.id)["pe"] == ""
    assert api.get(f"/api/v1/screeners/runs/{saved.id}?format=xlsx").status_code == 200
