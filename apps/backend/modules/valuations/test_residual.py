"""Retorno en exceso sobre el capital y DDM en dos etapas. Datos ficticios."""

from decimal import Decimal as D

import pytest

from .engine import ValuationError, residual_income
from .fair_value import plain
from .test_fair_value import run

BASE = {"book_value": 20, "roe": "0.15", "cost_of_equity": "0.10", "payout": 1, "years": 2}


def model(**kw):
    data = {k: D(str(v)) for k, v in {**BASE, **kw}.items() if k != "years"}
    return residual_income(**data, years=kw.get("years", BASE["years"]))


def test_dos_anos_calculados_a_mano():
    """Reparte todo: el capital sigue en 20 y el exceso es 1 cada año."""
    assert model()["value_per_share"] == pytest.approx(D(20) + 1 / D("1.1") + 1 / D("1.21"))
    # Sin repartir, el capital crece 15 %: el segundo exceso es 1.15
    r = model(payout=0)
    assert r["value_per_share"] == pytest.approx(D(20) + 1 / D("1.1") + D("1.15") / D("1.21"))
    assert [f["book_value"] for f in r["flows"]] == [20, 23]


@pytest.mark.parametrize("payout", [0, "0.4", 1])
def test_si_gana_justo_su_costo_vale_su_capital(payout):
    assert model(roe="0.10", payout=payout, years=9)["value_per_share"] == 20


@pytest.mark.parametrize("payout,keep", [("0.3", 0), ("0.3", "0.6"), (1, "0.9")])
def test_coincide_con_descontar_lo_que_reparte(payout, keep):
    """Otro camino: dividendos de esos años y, al final, el capital más el exceso que se va apagando."""
    roe, r, pay, w, years = D("0.18"), D("0.11"), D(str(payout)), D(str(keep)), 6
    book, total = D(20), D(0)
    for t in range(1, years + 1):
        excess = (roe - r) * book
        total += roe * pay * book / (1 + r) ** t
        book *= 1 + roe * (1 - pay)
    tail = sum(excess * w**k / (1 + r) ** k for k in range(1, 400))
    total += (book + tail) / (1 + r) ** years
    got = model(roe=roe, cost_of_equity=r, payout=payout, persistence=keep, years=years)["value_per_share"]
    assert got == pytest.approx(total, abs=D("1e-9"))


def test_un_roe_menor_al_costo_vale_menos_que_su_capital():
    assert model(roe="0.05")["value_per_share"] < 20


@pytest.mark.parametrize("bad", [{"payout": "1.2"}, {"payout": "-0.1"}, {"persistence": 1}, {"years": 0},
                                 {"cost_of_equity": 0}, {"roe": 3}])  # fmt: skip
def test_supuestos_fuera_de_rango(bad):
    with pytest.raises(ValuationError):
        model(**bad)


def test_un_capital_no_positivo_no_aplica():
    r = run(sector_kind="bank", residual={**BASE, "book_value": -1})
    assert r["evaluable"] is False and "libros" in r["methods"][0]["reason"]


def test_banco_con_roe_implicito_y_sensibilidad():
    r = run(sector_kind="bank", market_price=20, residual=BASE)
    m = r["methods"][0]
    assert m["applicable"] and r["central_value"] == m["value_per_share"]
    assert m["implied"]["solved"] and round(m["implied"]["implied_roe"], 6) == D("0.1")  # vale su capital
    grid = m["sensitivity"]
    assert grid["value_per_share"][2][2] == m["value_per_share"]
    assert grid["value_per_share"][2][0] < grid["value_per_share"][2][4]  # más ROE, más valor
    assert grid["value_per_share"][0][2] > grid["value_per_share"][4][2]  # más costo, menos valor
    assert any("capital regulatorio" in w for w in r["warnings"])
    plain(r)


def test_un_precio_imposible_no_inventa_un_roe():
    r = run(sector_kind="bank", market_price=10_000, residual=BASE)
    assert r["methods"][0]["implied"]["solved"] is False


def test_un_roe_muy_alto_se_advierte_y_un_fondo_no_aplica():
    warnings = run(residual={**BASE, "roe": "0.4", "payout": 0})["warnings"]
    assert any("rara vez" in w for w in warnings) and any("40 % al año" in w for w in warnings)
    assert run(instrument_class="ETF", residual=BASE)["evaluable"] is False


def test_dividendos_en_dos_etapas_desde_el_esperado():
    """d1 = 1.10 con 10 % inicial equivale a haber pagado 1.00."""
    common = {
        "mode": "two_stage",
        "g_high": "0.10",
        "years_high": 3,
        "g_stable": "0.03",
        "cost_of_equity": "0.09",
    }
    a = run(ddm={**common, "d1": "1.10"})["methods"][0]["value_per_share"]
    b = run(ddm={**common, "d0": "1"})["methods"][0]["value_per_share"]
    assert round(a, 12) == round(b, 12)
    same = {**common, "g_high": "0.03"}  # mismo crecimiento en las dos: igual que Gordon
    gordon = run(ddm={"d1": "1.10", "growth": "0.03", "cost_of_equity": "0.09"})["methods"][0]
    assert round(run(ddm={**same, "d1": "1.10"})["methods"][0]["value_per_share"], 9) == round(
        gordon["value_per_share"], 9
    )


def test_ev_ebitda_descuenta_la_deuda():
    block = {
        "method": "ev_ebitda",
        "metric": 100,
        "multiples": [10, 12, 14],
        "net_debt": 200,
        "diluted_shares": 50,
    }
    assert run(relative=[block])["methods"][0]["value_per_share"] == 20
