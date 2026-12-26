from datetime import date, timedelta

import pytest

from .compare import MAX_TICKERS, align
from .test_performance import END, load
from .test_sheet import client_for, instrument

URL = "/api/v1/technical/compare"


def days(first, *values, step=1):
    return {first + timedelta(days=i * step): float(v) for i, v in enumerate(values)}


def test_todas_parten_de_cero_el_primer_dia_comun():
    start = date(2026, 1, 1)
    out = align({"A": days(start, 50, 100, 80, 120), "B": days(start + timedelta(days=1), 10, 11, 9, 20)}, 12)
    # A tiene un día antes y B uno después: ninguno de los dos cuenta.
    assert out["days"] == [date(2026, 1, 2), date(2026, 1, 3), date(2026, 1, 4)]
    assert out["rows"]["A"]["points"] == [0, -20, 20] and out["rows"]["B"]["points"] == [0, 10, -10]
    assert out["rows"]["A"]["change_pct"] == "20.00" and out["rows"]["A"]["drawdown_pct"] == "-20.00"
    assert (out["full"], out["starts_late"], out["ends_early"]) == (False, "B", "A")
    assert out["rows"]["A"]["annual_pct"] is None and not out["holes"]


def test_el_periodo_empieza_en_el_cierre_anterior_y_avisa_los_huecos():
    values = days(date(2025, 12, 1), *range(100, 140))  # hasta el 9 de enero
    out = align({"A": values}, None)
    assert out["full"] and out["days"][0] == date(2025, 12, 31) and out["starts_late"] is None
    del values[date(2026, 1, 1)]
    assert not align({"A": values}, None)["holes"]
    for n in range(2, 9):
        values.pop(date(2026, 1, n))
    assert align({"A": values}, None)["holes"]


def test_sin_dias_en_comun_no_hay_grafica():
    a, b = days(date(2026, 1, 1), 1, 2, 3), days(date(2026, 2, 1), 1, 2, 3)
    assert align({"A": a, "B": b}, 12) is None and align({}, 12) is None


def test_compara_con_dividendos_sin_ellos_y_con_el_indice(db):
    aaa, voo = instrument("AAA", currency="USD"), instrument("VOO", currency="USD")
    load(aaa, [(100, 98)] + [(98, 98)] * 399)  # paga 2 y ya no se mueve
    load(voo, [(200, 200)] * 399 + [(220, 220)])
    _, client = client_for("ana")
    data = client.get(URL, {"tickers": "aaa,AAA", "period": "3y"}).json()
    rows = {r["ticker"]: r for r in data["rows"]}
    assert rows["AAA"]["change_pct"] == "0.00" and rows["VOO"]["change_pct"] == "10.00"
    assert rows["VOO"]["index"] and not rows["AAA"]["index"] and rows["AAA"]["annual_pct"] == "0.00"
    assert data["full"] is False and len(data["days"]) == len(rows["AAA"]["points"]) == 400
    plain = client.get(URL, {"tickers": "AAA", "period": "3y", "dividends": "0", "index": "0"}).json()
    assert [(r["ticker"], r["change_pct"]) for r in plain["rows"]] == [("AAA", "-2.00")]
    # El fondo pedido por su nombre no se repite como índice.
    alone = client.get(URL, {"tickers": "VOO,AAA", "period": "1m"}).json()
    assert [(r["ticker"], r["index"]) for r in alone["rows"]] == [("VOO", False), ("AAA", False)]
    assert alone["days"][0] == str(date(END.year, END.month - 1, END.day))


def test_dice_cual_falta_y_valida_lo_que_se_pide(db):
    load(instrument("AAA"), [(100, 100), (110, 110)])
    instrument("BBB")
    _, client = client_for("ana")
    data = client.get(URL, {"tickers": "AAA,BBB,ZZZ"}).json()
    assert [r["ticker"] for r in data["rows"]] == ["AAA"]
    assert [m["ticker"] for m in data["missing"]] == ["BBB", "ZZZ", "S&P 500"]
    empty = client.get(URL, {"tickers": "ZZZ"}).json()
    assert empty["rows"] == [] and empty["missing"][0]["ticker"] == "ZZZ"
    many = ",".join(f"T{n}" for n in range(MAX_TICKERS + 1))
    for params in (
        {},
        {"tickers": " , "},
        {"tickers": many},
        {"tickers": "AAA", "period": "9y"},
        {"tickers": "A" * 21},
    ):
        assert client.get(URL, params).status_code == 400, params


@pytest.mark.parametrize("period", ["1m", "6m", "ytd", "1y", "3y", "5y"])
def test_todos_los_periodos_responden(db, period):
    load(instrument("AAA"), [(100 + n % 7, 100 + n % 7) for n in range(60)])
    _, client = client_for("ana")
    data = client.get(URL, {"tickers": "AAA", "period": period}).json()
    assert data["rows"][0]["points"][0] == 0 and data["full"] is (period == "1m")
