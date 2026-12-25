import random
from datetime import UTC, date, datetime
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from modules.accounts.models import InvestmentAccount
from modules.imports.models import PositionSnapshot
from modules.instruments.models import Instrument, InstrumentIdentifier
from modules.portfolio.services import record_buy
from modules.pricing.services import record_fx, record_price

from . import goal, goal_api
from .goal_models import InvestmentGoal

URL = "/api/v1/portfolio/goal"
TODAY = date(2026, 1, 15)
NOW = datetime.now(UTC)


def simulate(start, monthly, annual_pct, months):
    """Cálculo aparte, mes por mes y con float."""
    value, rate = float(start), (1 + float(annual_pct) / 100) ** (1 / 12)
    for _ in range(months):
        value = value * rate + float(monthly)
    return value


def run(**over):
    args = {
        "start": D(1000), "target": D(5000), "monthly": D(100), "today": TODAY, "target_month": date(2028, 1, 1),
        "rates": {"low": D(0), "mid": D(5), "high": D(10)},
    }  # fmt: skip
    return goal.project(**args | over)


def test_sin_rendimiento_solo_cuenta_lo_que_metes():
    out = run()
    low = out["scenarios"][0]
    assert out["months"] == 24 and out["contributed"] == 2400 and out["progress_pct"] == 20
    assert low["final"] == 3400 and low["growth"] == 0 and low["difference"] == -1600 and not low["reaches"]
    assert low["reached_month"] == date(2029, 5, 1)  # 40 meses de 100
    assert round(low["monthly_needed"], 4) == D("166.6667")
    assert [p["month"] for p in out["path"]] == [date(2027, 1, 1), date(2028, 1, 1)]
    assert out["path"][0]["paid"] == 2200 and out["path"][-1]["values"]["low"] == 3400


def test_un_ano_al_diez_por_ciento_crece_exactamente_diez():
    out = run(monthly=D(0), target_month=date(2027, 1, 1), rates={"high": D(10)})
    assert round(out["scenarios"][0]["final"], 20) == 1100


def test_coincide_con_una_simulacion_mes_por_mes():
    rng = random.Random(7)
    for _ in range(200):
        start, monthly = D(rng.randrange(0, 500_000)), D(rng.randrange(0, 20_000))
        pct, months = D(rng.randrange(-3000, 3000)) / 100, rng.randrange(1, 601)
        got = float(goal.future_value(start, monthly, pct, months))
        assert got == pytest.approx(simulate(start, monthly, pct, months), rel=1e-7, abs=1e-6)


def test_la_aportacion_y_el_rendimiento_necesarios_llegan_justo_a_la_meta():
    out = run()
    mid = out["scenarios"][1]
    assert abs(goal.future_value(D(1000), mid["monthly_needed"], D(5), 24) - 5000) < D("0.0001")
    rate = out["rate_needed_pct"]
    assert goal.future_value(D(1000), D(100), rate, 24) >= 5000
    assert goal.future_value(D(1000), D(100), rate - D("0.001"), 24) < 5000


def test_meta_ya_alcanzada_y_meta_imposible():
    done = run(start=D(6000))
    assert done["progress_pct"] == 100 and done["rate_needed_pct"] == 0
    assert done["scenarios"][0]["reached_month"] == date(2026, 1, 1)
    assert done["scenarios"][0]["monthly_needed"] == 0
    never = run(start=D(0), monthly=D(0))
    assert never["rate_needed_pct"] is None
    assert all(s["reached_month"] is None and s["final"] == 0 for s in never["scenarios"])


def test_la_inflacion_solo_anade_el_valor_en_dinero_de_hoy():
    plain, real = run(), run(inflation=D(4))
    assert plain["target_today"] is None and plain["scenarios"][0]["final_today"] is None
    assert real["scenarios"][0]["final"] == plain["scenarios"][0]["final"]
    assert round(real["target_today"], 6) == round(D(5000) / D("1.0816"), 6)


def test_fuera_de_plazo_no_calcula():
    for month in (date(2026, 1, 1), date(2025, 12, 1), date(2076, 2, 1)):
        with pytest.raises(ValueError):
            run(target_month=month)


@pytest.fixture
def world(db, monkeypatch):
    monkeypatch.setattr(goal_api, "_today", lambda: TODAY)
    user = get_user_model().objects.create_user("ana", password="x")
    account = InvestmentAccount.objects.create(owner=user, name="GBM", broker="GBM_USA")
    ins = Instrument.objects.create(asset_class="STOCK", name="AAA", quantity_scale=8, currency="USD")
    InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value="AAA")
    record_buy(
        account=account,
        instrument=ins,
        quantity=D(9),
        price=D(90),
        executed_at=datetime(2025, 6, 2, tzinfo=UTC),
    )
    client = APIClient()
    client.force_authenticate(user)
    return client, user, account, ins


BODY = {
    "amount": "40000", "currency": "MXN", "target_month": "2028-01", "monthly": "500",
    "low_pct": "0", "mid_pct": "5", "high_pct": "10", "inflation_pct": "",
}  # fmt: skip


def priced(account, ins):
    record_price(ins, D(100), "MANUAL", NOW)
    PositionSnapshot.objects.create(account=account, file_sha256="a" * 64, as_of=NOW, cash_amount=D(100))


def test_parte_del_valor_de_hoy_con_efectivo_en_la_moneda_de_la_meta(world):
    client, _, account, ins = world
    priced(account, ins)
    assert client.get(URL).json()["goal"] is None
    record_fx("USD", "MXN", D(20), "MANUAL", NOW)
    d = client.put(URL, BODY, format="json").json()
    assert d["start"]["value"] == "20000.000000" and d["start"]["warnings"] == []  # (9 × 100 + 100) × 20
    assert d["start"]["fx"]["rate"] == "20.000000"
    assert d["projection"]["scenarios"][0]["final"] == "32000.000000"
    assert d["projection"]["progress_pct"] == "50.000000"
    d = client.put(URL, BODY | {"currency": "USD", "amount": "2000"}, format="json").json()
    assert d["start"]["value"] == "1000.000000" and d["start"]["fx"] is None
    assert InvestmentGoal.objects.count() == 1  # se reemplaza
    assert client.get(URL).json() == d
    assert client.delete(URL).status_code == 204
    assert client.get(URL).json()["goal"] is None


def test_si_falta_un_dato_no_hay_proyeccion_y_dice_cual(world):
    client, _, _account, ins = world
    d = client.put(URL, BODY, format="json").json()
    assert d["projection"] is None and "Falta el precio de AAA" in d["reason"]
    record_price(ins, D(100), "MANUAL", NOW)
    assert "tipo de cambio" in client.get(URL).json()["reason"]
    d = client.put(URL, BODY | {"currency": "USD"}, format="json").json()
    assert d["start"]["value"] == "900.000000" and "efectivo" in d["start"]["warnings"][0]


def test_una_meta_vencida_se_dice(world, monkeypatch):
    client, _, account, ins = world
    priced(account, ins)
    client.put(URL, BODY | {"currency": "USD"}, format="json")
    monkeypatch.setattr(goal_api, "_today", lambda: date(2028, 1, 3))
    d = client.get(URL).json()
    assert d["projection"] is None and "ya llegó" in d["reason"] and d["goal"]["amount"] == "40000.000000"


@pytest.mark.parametrize(
    "bad",
    [
        {"amount": "0"}, {"amount": ""}, {"amount": "1e30"}, {"amount": "NaN"}, {"amount": True}, {"amount": [1]},
        {"monthly": "-1"}, {"monthly": None}, {"monthly": "9" * 40}, {"currency": "EUR"}, {"currency": ["MXN"]},
        {"target_month": "2026-01"}, {"target_month": "2025-06"}, {"target_month": "2090-01"},
        {"target_month": "0000-05"}, {"target_month": "2028-13"}, {"target_month": "2028-1"}, {"target_month": 5},
        {"low_pct": "6"}, {"high_pct": "51"}, {"low_pct": "-60"}, {"inflation_pct": "-1"}, {"inflation_pct": "x"},
    ],
)  # fmt: skip
def test_datos_invalidos_se_rechazan_sin_guardar(world, bad):
    client = world[0]
    assert client.put(URL, BODY | bad, format="json").status_code == 400
    assert not InvestmentGoal.objects.exists()


def test_cuerpo_que_no_es_objeto_y_limites_extremos(world):
    client, _, account, ins = world
    priced(account, ins)
    assert client.put(URL, [1], format="json").status_code == 400
    extreme = BODY | {
        "currency": "USD", "amount": "1000000000000", "monthly": "1000000000000", "target_month": "2076-01",
        "low_pct": "-50", "mid_pct": "50", "high_pct": "50", "inflation_pct": "50",
    }  # fmt: skip
    d = client.put(URL, extreme, format="json")
    assert d.status_code == 200 and len(d.json()["projection"]["path"]) == 50


def test_cada_usuario_ve_solo_su_meta(world):
    client, _, account, ins = world
    priced(account, ins)
    client.put(URL, BODY | {"currency": "USD"}, format="json")
    other = APIClient()
    other.force_authenticate(get_user_model().objects.create_user("eva", password="x"))
    assert other.get(URL).json()["goal"] is None
    other.delete(URL)
    assert client.get(URL).json()["goal"] is not None
    assert APIClient().get(URL).status_code in (401, 403)
