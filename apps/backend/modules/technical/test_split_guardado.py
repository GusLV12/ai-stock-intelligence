"""Lo que el usuario guardó antes de un split (dibujos, valuaciones, tesis) se compara en la base actual."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from modules.fundamentals.screener import _valuation_for
from modules.instruments.models import Instrument, InstrumentIdentifier
from modules.intelligence.thesis_models import InvestmentThesis, ThesisFollowUp
from modules.valuations.models import Valuation

from .models import ChartDrawing, TechnicalClose

SPLIT = date(2026, 11, 12)
BEFORE, AFTER = datetime(2026, 11, 9, 18, tzinfo=UTC), datetime(2026, 11, 13, 18, tzinfo=UTC)


@pytest.fixture
def ctx(db):
    user = get_user_model().objects.create_user("ana")
    ins = Instrument.objects.create(asset_class="STOCK", name="AAA")
    InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value="AAA")
    for i in range(8):
        day = date(2026, 11, 7) + timedelta(i)
        TechnicalClose.objects.create(
            instrument=ins,
            date=day,
            close=100 if day < SPLIT else 50,
            adj_close=50,
            currency="USD",
            provider="P",
        )
    api = APIClient()
    api.force_authenticate(user)
    return api, user, ins


def at(obj, when):
    type(obj).objects.filter(pk=obj.pk).update(created_at=when)
    obj.refresh_from_db()
    return obj


def test_los_dibujos_anteriores_al_split_se_muestran_en_la_base_actual(ctx):
    api, user, ins = ctx
    points = [{"time": "2026-11-08", "price": "100"}, {"time": "2026-11-10", "price": "90.5"}]
    old = at(ChartDrawing.objects.create(user=user, instrument=ins, kind="trend", points=points), BEFORE)
    at(ChartDrawing.objects.create(user=user, instrument=ins, kind="trend", points=points), AFTER)
    first, second = api.get(f"/api/v1/technical/drawings?instrument_id={ins.id}").json()
    assert [p["price"] for p in first["points"]] == ["50", "45.25"] and first["split_ratio"] == "2"
    assert [D(p["price"]) for p in second["points"]] == [100, D("90.5")] and "split_ratio" not in second
    old.refresh_from_db()
    assert old.points == points  # lo guardado no cambia


def test_el_fair_value_y_el_margen_usan_la_base_del_precio(ctx):
    api, user, ins = ctx
    out = {"evaluable": True, "central_value": "120", "valuation_range": {"low": "110", "high": "130"}}
    v = at(
        Valuation.objects.create(user=user, instrument=ins, model_version="v", inputs={}, output=out), BEFORE
    )
    fv = api.get(f"/api/v1/technical/chart-events?instrument_id={ins.id}").json()["fair_value"]
    assert (fv["central_value"], fv["low"], fv["high"], fv["split_ratio"]) == ("60", "55", "65", "2")
    margin = _valuation_for(user, ins, D(50), None, date(2026, 11, 14))["margin_of_safety"]
    assert round(margin, 4) == D("0.1667")  # sin ajustar habría dado 58 %
    before = _valuation_for(user, ins, D(100), None, date(2026, 11, 10))["margin_of_safety"]
    assert round(before, 4) == D("0.1667")
    at(v, AFTER)
    fv = api.get(f"/api/v1/technical/chart-events?instrument_id={ins.id}").json()["fair_value"]
    assert (fv["central_value"], fv["split_ratio"]) == ("120", None)


def test_un_split_no_cuenta_como_caida_desde_la_tesis(ctx):
    api, user, ins = ctx
    src = {"provider": "P", "observed_at": BEFORE.isoformat()}
    t = InvestmentThesis.objects.create(
        user=user, instrument=ins, title="t", strategy="swing", thesis="x", risks="x", invalidation="x",
        price=100, price_source=src,
    )  # fmt: skip
    for price, when in ((110, BEFORE + timedelta(1)), (55, AFTER)):
        ThesisFollowUp.objects.create(
            thesis=t, note="n", price=price, price_source={"provider": "P", "observed_at": when.isoformat()}
        )
    follow = api.get(f"/api/v1/portfolio/theses/{t.id}").json()["follow_ups"]
    assert [round(float(f["change_since_thesis"]), 4) for f in follow] == [0.1, 0.1]
