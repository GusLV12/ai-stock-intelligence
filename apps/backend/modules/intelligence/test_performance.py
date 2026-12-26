from datetime import date, timedelta
from decimal import Decimal as D

import pytest

from modules.pricing.history_models import DailyClose
from modules.technical.models import TechnicalClose

from . import performance as perf
from .test_sheet import client_for, instrument

END = date(2026, 12, 18)


def load(ins, prices, end=END):
    """`prices`: [(cierre, ajustado)], un día natural por vela, hasta `end`."""
    first = end - timedelta(days=len(prices) - 1)
    DailyClose.objects.bulk_create(
        DailyClose(instrument=ins, date=first + timedelta(days=i), close=D(str(c)), adj_close=D(str(a)),
                   currency="USD", provider="YAHOO_UNOFFICIAL")
        for i, (c, a) in enumerate(prices)
    )  # fmt: skip


def by_label(ins, ticker="AAA"):
    data = perf.performance(ins, ticker)
    return data, {r["label"]: r for r in data["rows"]}


def test_dividendo_reinvertido_calculado_a_mano():
    # Cierra en 100, paga 2 con ex-dividendo al día siguiente (abre y cierra en 98) y termina en 107.80.
    d = [date(2026, 1, i) for i in (1, 2, 3)]
    rows = perf.growth([(d[0], 100.0, 98.0), (d[1], 98.0, 98.0), (d[2], 107.8, 107.8)])
    assert rows[-1][1] == pytest.approx(107.8)
    assert rows[-1][2] / rows[0][2] == pytest.approx(1.10)  # 7.8 % por precio y 10 % con el dividendo


def test_un_split_no_es_una_caida_ni_un_dividendo():
    d = [date(2026, 1, i) for i in (1, 2, 3)]
    rows = perf.growth([(d[0], 100.0, 50.0), (d[1], 50.0, 50.0), (d[2], 55.0, 55.0)])
    assert rows[-1][1] / rows[0][1] == pytest.approx(1.10) and rows[-1][2] / rows[0][2] == pytest.approx(1.10)


def test_la_frontera_entre_dos_descargas_no_resta():
    # La vela vieja quedó sin el ajuste de un dividendo posterior, que sí se ve en las nuevas.
    d = [date(2026, 1, i) for i in range(1, 5)]
    rows = perf.growth([(d[0], 100, 100), (d[1], 100, 98), (d[2], 98, 98), (d[3], 98, 98)])
    assert rows[-1][2] / rows[0][2] == pytest.approx(1.0)


def test_periodos_indice_y_anualizado(db):
    ins, voo = instrument("AAA"), instrument("VOO")
    load(ins, [(100, 100)] * 1097 + [(150, 150)])  # tres años y un día: 100 → 150
    load(voo, [(200, 200)] * 1097 + [(220, 220)])
    data, rows = by_label(ins)
    assert list(rows) == ["1 mes", "6 meses", "Este año", "1 año", "3 años"] and data["missing"] == ["5 años"]
    assert (rows["3 años"]["total_pct"], rows["3 años"]["index_pct"]) == ("50.00", "10.00")
    assert float(rows["3 años"]["annual_pct"]) == pytest.approx(14.47, abs=0.02)  # 1.5 ** (1/3)
    assert rows["1 año"]["annual_pct"] is None and rows["Este año"]["from"] == date(2025, 12, 31)
    assert data["index"] == "VOO" and data["as_of"] == END
    assert by_label(voo, "VOO")[0]["index"] is None  # no se compara consigo mismo


def test_indice_atrasado_o_sin_cierres_no_inventa(db):
    ins, voo = instrument("AAA"), instrument("VOO")
    assert "Técnico" in perf.performance(ins, "AAA")["reason"]
    load(ins, [(100, 100)] * 40)
    load(voo, [(200, 200)] * 40, end=END - timedelta(days=30))
    data, rows = by_label(ins)
    assert (
        data["index"] is None and rows["1 mes"]["index_pct"] is None and rows["1 mes"]["price_pct"] == "0.00"
    )


def test_fin_de_mes_y_bisiesto():
    assert perf._months_before(date(2026, 3, 31), 1) == date(2026, 2, 28)
    assert perf._months_before(date(2024, 2, 29), 12) == date(2023, 2, 28)


def test_la_ficha_incluye_el_rendimiento(db):
    ins = instrument("AAA")
    load(ins, [(100, 100)] * 40 + [(110, 110)])
    _, client = client_for("demo")
    data = client.get("/api/v1/research/sheet?ticker=AAA").json()["performance"]
    assert data["rows"][0]["price_pct"] == "10.00" and data["provider"] == "YAHOO_UNOFFICIAL"


@pytest.mark.parametrize(("shorter_by", "newest"), [(3, True), (perf.SPARE + 5, False)])
def test_entre_dos_historiales_casi_iguales_manda_el_mas_reciente(db, shorter_by, newest):
    ins = instrument("AAA")
    load(ins, [(100, 100)] * 100, END - timedelta(days=4))
    count = 100 - shorter_by
    TechnicalClose.objects.bulk_create(
        TechnicalClose(instrument=ins, date=END - timedelta(days=n), close=D(120), adj_close=D(120), currency="USD",
                       provider="YAHOO_UNOFFICIAL")
        for n in range(count)
    )  # fmt: skip
    rows, _ = perf._series(ins.id)
    assert (rows[-1][0] == END) is newest and len(rows) == (count if newest else 100)
