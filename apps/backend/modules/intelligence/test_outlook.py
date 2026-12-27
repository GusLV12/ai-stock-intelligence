import math
import random
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient

from modules.accounts.models import InvestmentAccount
from modules.imports.models import PositionSnapshot
from modules.instruments.models import Instrument, InstrumentIdentifier
from modules.portfolio.services import record_buy
from modules.pricing.history_models import DailyClose
from modules.pricing.services import record_price

from . import outlook
from .models import PortfolioPolicy

URL = "/api/v1/portfolio/outlook"
START = date(2021, 1, 1)
NOW = datetime.now(UTC)


def closes(changes, start=START, first=100.0):
    price, out = first, [(start, first)]
    for i, change in enumerate(changes, start=1):
        price *= 1 + change
        out.append((start + timedelta(days=i), price))
    return out


def noise(n, seed=3, size=0.01, mean=0.0):
    rng = random.Random(seed)
    return [rng.gauss(mean, size) for _ in range(n)]


def test_percentil_interpola():
    assert outlook.quantile([1.0, 2.0, 3.0, 4.0], 0.5) == 2.5
    assert outlook.quantile([1.0, 2.0], 1.0) == 2.0 and outlook.quantile([5.0], 0.1) == 5.0


def test_la_serie_usa_el_mismo_dia_y_el_efectivo_amortigua():
    a, b = noise(300, 1), noise(300, 2)
    got = outlook.portfolio_logs({"A": closes(a), "B": closes(b)}, {"A": 0.5, "B": 0.3, "CASH": 0.2})
    assert got["reason"] is None and got["covered"] == 1 and got["starts_late"] is None
    assert got["logs"] == pytest.approx([math.log1p(0.5 * x + 0.3 * y) for x, y in zip(a, b, strict=True)])


def test_un_dia_que_falta_en_una_no_pierde_el_cambio_de_la_otra():
    a, b = closes(noise(300, 1)), closes(noise(300, 2))
    got = outlook.portfolio_logs({"A": a, "B": b[:100] + b[101:]}, {"A": 1.0, "B": 0.0001})
    assert len(got["logs"]) == 299
    assert sum(got["logs"]) == pytest.approx(math.log(a[-1][1] / a[0][1]), abs=1e-3)


def test_lo_que_no_tiene_historial_se_reparte_o_impide_el_calculo():
    series = {"A": closes(noise(300))}
    ok = outlook.portfolio_logs(series, {"A": 0.72, "B": 0.08, "CASH": 0.2})
    assert ok["reason"] is None and ok["without_history"] == ["B"] and ok["covered"] == pytest.approx(0.9)
    assert ok["logs"][0] == pytest.approx(math.log1p(0.8 * noise(300)[0]))  # A representa todo lo invertido
    assert "70%" in outlook.portfolio_logs(series, {"A": 0.7, "B": 0.3})["reason"]
    assert "efectivo" in outlook.portfolio_logs({}, {"CASH": 1.0})["reason"]


def test_historial_corto_o_que_no_coincide_se_dice():
    assert "0%" in outlook.portfolio_logs({"A": closes(noise(252 - 1))}, {"A": 1.0})["reason"]
    assert outlook.portfolio_logs({"A": closes(noise(252))}, {"A": 1.0})["reason"] is None
    late = closes(noise(300), START + timedelta(days=200))
    got = outlook.portfolio_logs({"A": closes(noise(300)), "B": late}, {"A": 0.5, "B": 0.5})
    assert "100 días" in got["reason"] and got["logs"] == []
    late = outlook.portfolio_logs({"A": closes(noise(600)), "B": late}, {"A": 0.5, "B": 0.5})
    assert late["starts_late"] == "B" and len(late["logs"]) == 300


def test_sin_altibajos_todos_los_caminos_dan_el_rendimiento_supuesto():
    run = outlook.simulate([0.001] * 300, 12, 0.10, 0.2, paths=50)
    assert run["path"][-1] == pytest.approx([0.10] * 5) and run["path"][5] == pytest.approx(
        [1.1**0.5 - 1] * 5
    )
    assert run["loss_share"] == run["fall_share"] == 0 and run["typical_fall"] == pytest.approx(0)


def test_el_rendimiento_del_pasado_no_se_usa():
    logs = [math.log1p(x) for x in noise(1000)]
    boom = [x + 0.002 for x in logs]  # el mismo historial, pero con una subida enorme
    a, b = (outlook.simulate(x, 6, 0.0, 0.2, paths=500) for x in (logs, boom))
    assert a["path"][-1] == pytest.approx(b["path"][-1]) and a["loss_share"] == pytest.approx(
        b["loss_share"], abs=0.01
    )


def test_coincide_con_la_teoria_cuando_los_dias_son_independientes():
    logs = noise(5000, seed=11)
    run = outlook.simulate(logs, 12, 0.0, 0.2, paths=8000)
    spread = 0.01 * math.sqrt(252) * 1.2816  # percentil 90 de una normal
    low, _, middle, _, high = (math.log1p(v) for v in run["path"][-1])
    assert middle == pytest.approx(0, abs=0.012)
    assert high == pytest.approx(spread, rel=0.08) and low == pytest.approx(-spread, rel=0.08)


def test_la_caida_se_mide_dentro_y_entre_los_bloques():
    """Reconstruye cada camino día por día con el mismo sorteo y compara la mayor caída."""
    logs = noise(400, seed=5, size=0.02)
    run = outlook.simulate(logs, 6, 0.05, 0.15, paths=300)
    rng, shift = random.Random(outlook.SEED), math.log1p(0.05) / 252 - sum(logs) / 400
    falls, ends = [], []
    for _ in range(300):
        value = peak = 1.0
        worst = 0.0
        for _ in range(6):
            start = rng.randrange(400)
            for i in range(21):
                value *= math.exp(logs[(start + i) % 400] + shift)
                peak = max(peak, value)
                worst = max(worst, 1 - value / peak)
        falls.append(worst)
        ends.append(value - 1)
    assert run["fall_share"] == sum(f >= 0.15 for f in falls) / 300
    assert run["typical_fall"] == pytest.approx(outlook.quantile(sorted(falls), 0.5))
    assert run["worst_5"] == pytest.approx(outlook.quantile(sorted(ends), 0.05), abs=1e-3)
    assert run["loss_share"] == sum(e < 0 for e in ends) / 300


def test_es_reproducible():
    logs = noise(300)
    assert outlook.simulate(logs, 3, 0.05, 0.2, paths=200) == outlook.simulate(logs, 3, 0.05, 0.2, paths=200)


def test_la_prueba_no_mira_el_futuro_y_cuenta_bien():
    logs = noise(252 + 21 * 12)
    calm = outlook.backtest(logs, 1, 0.0)
    assert calm["tests"] == 12 and calm["inside"] + calm["below"] + calm["above"] == 12 and calm["fits"]
    # Un desplome posterior no ensancha el rango con el que se le juzga.
    crash = outlook.backtest(noise(252, size=0.001) + [-0.03] * 21 * 12, 1, 0.0)
    assert crash["below"] >= 1 and crash["above"] == 0
    first = outlook.backtest(noise(252, size=0.001) + [-0.03] * 21, 1, 0.0)
    assert first["below"] == first["tests"] == 1 and first["fits"] is None  # una sola vez no prueba nada
    wild = outlook.backtest(noise(252, size=0.001) + noise(21 * 20, size=0.05), 1, 0.0)
    assert wild["inside"] < 16
    assert outlook.backtest(noise(260), 1, 0.0)["tests"] == 0


def test_que_tan_raro_es_un_resultado():
    assert outlook._as_rare(8, 10, 0.8) == pytest.approx(1)
    assert outlook._as_rare(0, 10, 0.8) == pytest.approx(0.2**10)
    assert outlook._as_rare(4, 10, 0.8) < 0.05 < outlook._as_rare(6, 10, 0.8)


def test_meta_con_altibajos():
    flat = outlook.goal_swings([0.0] * 300, 1000, 100, 3400, 24, {"low": 0.0, "high": 0.1})
    assert flat["scenarios"]["low"] == pytest.approx({"low": 3400, "high": 3400, "reach_share": 1})
    logs = noise(600)
    run = outlook.goal_swings(logs, 1000, 100, 3400, 24, {"low": 0.0, "mid": 0.05, "high": 0.10})["scenarios"]
    assert run["low"]["low"] < 3400 < run["low"]["high"]
    assert run["low"]["reach_share"] < run["mid"]["reach_share"] < run["high"]["reach_share"]
    assert outlook.goal_swings(logs, 1000, 100, 3400, 600, {"low": 0.0})["paths"] == 1000


@pytest.fixture
def world(db):
    user = get_user_model().objects.create_user("ana", password="x")
    account = InvestmentAccount.objects.create(owner=user, name="GBM", broker="GBM_USA")
    ins = Instrument.objects.create(asset_class="STOCK", name="AAA", quantity_scale=8, currency="USD")
    InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value="AAA")
    record_buy(
        account=account, instrument=ins, quantity=D(9), price=D(90), executed_at=datetime(2025, 6, 2, tzinfo=UTC)
    )  # fmt: skip
    client = APIClient()
    client.force_authenticate(user)
    return client, user, account, ins


def ready(account, ins, days=700):
    record_price(ins, D(100), "MANUAL", NOW)
    PositionSnapshot.objects.create(account=account, file_sha256="a" * 64, as_of=NOW, cash_amount=D(100))
    first = timezone.localdate() - timedelta(days=days)
    DailyClose.objects.bulk_create(
        DailyClose(instrument=ins, date=day, close=D(str(round(p, 4))), currency="USD", provider="T")
        for day, p in closes(noise(days - 1), first)
    )


def test_api_parte_del_valor_de_hoy(world):
    client, user, account, ins = world
    ready(account, ins)
    d = client.get(URL).json()
    assert d["evaluable"] and d["value_usd"] == "1000.000000" and len(d["path"]) == 13
    assert set(d["path"][0].values()) == {0, "1000.000000"}
    last = d["path"][-1]
    assert D(last["p10"]) < D(last["p25"]) < D(last["p50"]) < D(last["p75"]) < D(last["p90"])
    assert D(d["worst_5_usd"]) < D(last["p10"]) and D(d["best_5_usd"]) > D(last["p90"])
    assert d["fall_limit_pct"] == "20.000000" and d["fall_limit_is_policy"] is False
    assert [b["months"] for b in d["backtests"]] == [1, 3] and d["backtests"][0]["fits"] is not None
    assert d["history"]["days"] == 699 and d["history"]["providers"] == ["T"]
    PortfolioPolicy.objects.create(user=user, max_drawdown_pct=D(5))
    tight = client.get(URL, {"months": "24", "annual_pct": "10", "years": "3"}).json()
    assert (
        tight["fall_limit_is_policy"]
        and D(tight["fall_share"]) > D(d["fall_share"])
        and len(tight["path"]) == 25
    )
    assert D(tight["path"][12]["p50"]) > D(last["p50"])


def test_api_dice_que_falta(world):
    client, _, account, ins = world
    assert "Falta el precio de AAA" in client.get(URL).json()["reason"]
    ready(account, ins, days=100)
    d = client.get(URL).json()
    assert not d["evaluable"] and "un año de cierres" in d["reason"] and "path" not in d
    nobody = APIClient()
    nobody.force_authenticate(get_user_model().objects.create_user("eva", password="x"))
    assert "posiciones" in nobody.get(URL).json()["reason"]
    assert APIClient().get(URL).status_code in (401, 403)


@pytest.mark.parametrize(
    "bad", [{"months": "7"}, {"months": "x"}, {"years": "2"}, {"annual_pct": "51"}, {"annual_pct": "NaN"}]
)
def test_api_rechaza_opciones_raras(world, bad):
    assert world[0].get(URL, bad).status_code == 400


def test_la_meta_muestra_los_altibajos_o_por_que_no(world):
    client, _, account, ins = world
    ready(account, ins)
    body = {
        "amount": "4000", "currency": "USD", "target_month": f"{date.today().year + 2}-01", "monthly": "100",
        "low_pct": "0", "mid_pct": "5", "high_pct": "10",
    }  # fmt: skip
    d = client.put("/api/v1/portfolio/goal", body, format="json").json()
    low, swings = d["projection"]["scenarios"][0], d["swings"]["scenarios"]["low"]
    assert D(swings["low"]) < D(low["final"]) < D(swings["high"]) and 0 <= D(swings["reach_share"]) <= 1
    DailyClose.objects.all().delete()
    d = client.get("/api/v1/portfolio/goal").json()
    assert d["swings"]["scenarios"] is None and "cierres" in d["swings"]["reason"] and d["projection"]
