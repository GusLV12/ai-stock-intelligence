from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from modules.instruments.models import Instrument, InstrumentIdentifier
from modules.pricing.services import record_price

from .alerts import describe, evaluate
from .models import PriceAlert, TechnicalClose

SPLIT = date(2026, 11, 12)
CREATED = datetime(2026, 11, 9, 18, tzinfo=UTC)
NOW = datetime(2026, 11, 15, 18, tzinfo=UTC)


@pytest.fixture
def ctx(db):
    user = get_user_model().objects.create_user("ana")
    ins = Instrument.objects.create(asset_class="STOCK", name="AAA")
    InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value="AAA")
    return user, ins


def closes(ins, after_split=True):
    for i in range(8 if after_split else 4):
        day = date(2026, 11, 7) + timedelta(i)
        TechnicalClose.objects.create(
            instrument=ins, date=day, close=100 if day < SPLIT else 50, adj_close=50 if after_split else 100,
            currency="USD", provider="P",
        )  # fmt: skip


def alert(user, ins, kind, threshold, created=CREATED):
    a = PriceAlert.objects.create(user=user, instrument=ins, kind=kind, threshold=threshold)
    PriceAlert.objects.filter(pk=a.pk).update(created_at=created)
    a.refresh_from_db()
    return a


def test_el_umbral_se_convierte_a_la_base_nueva(ctx):
    user, ins = ctx
    closes(ins)
    low, high = alert(user, ins, "PRICE_BELOW", 90), alert(user, ins, "PRICE_ABOVE", 110)
    assert evaluate([low, high]) == []  # 50 equivale a 100: ninguna se cumple
    record_price(ins, D(44), "MANUAL", NOW)
    assert evaluate([low, high]) == [low]
    assert low.triggered_detail["threshold"] == "45"
    assert low.triggered_detail["original_threshold"] == "90"
    assert "split" in describe(low)[1]
    low.refresh_from_db()
    assert low.threshold == 90  # lo guardado no cambia


def test_una_alerta_posterior_al_split_no_se_toca(ctx):
    user, ins = ctx
    closes(ins)
    a = alert(user, ins, "PRICE_BELOW", 51, created=datetime(2026, 11, 13, 18, tzinfo=UTC))
    assert evaluate([a]) == [a]
    assert a.triggered_detail["threshold"] == "51" and "split_ratio" not in a.triggered_detail


def test_sin_historial_nuevo_se_dispara_pero_avisa(ctx):
    user, ins = ctx
    closes(ins, after_split=False)
    record_price(ins, D(50), "MANUAL", NOW)
    a = alert(user, ins, "PRICE_BELOW", 90)
    assert evaluate([a]) == [a]
    assert a.triggered_detail["possible_split_since"] == "2026-11-10"
    assert "revisa si hubo un split" in describe(a)[1]


def test_la_lista_muestra_el_umbral_equivalente(ctx):
    user, ins = ctx
    closes(ins)
    alert(user, ins, "PRICE_BELOW", 90)
    api = APIClient()
    api.force_authenticate(user)
    row = api.get("/api/v1/technical/alerts").json()[0]
    assert (float(row["threshold"]), float(row["current_threshold"])) == (90, 45)
