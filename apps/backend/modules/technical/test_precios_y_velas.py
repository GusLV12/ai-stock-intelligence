from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from modules.accounts.models import InvestmentAccount
from modules.instruments.models import Instrument
from modules.portfolio.services import record_buy
from modules.pricing.models import DailyClose
from modules.pricing.services import record_price

from .api import _bars_for, _bulk_bars_for
from .models import TechnicalClose

TODAY = date(2026, 12, 18)


def closes(model, instrument, provider, last, count, close=10):
    for n in range(count):
        model.objects.create(
            instrument=instrument, provider=provider, date=last - timedelta(days=n), close=close
        )


@pytest.fixture
def instrument(db):
    return Instrument.objects.create(asset_class="STOCK", name="Ficticia")


@pytest.mark.parametrize("model", [DailyClose, TechnicalClose])
def test_un_proveedor_al_dia_desplaza_a_uno_atrasado_con_mas_velas(instrument, model):
    closes(model, instrument, "ATRASADO", TODAY - timedelta(days=60), 200)
    closes(model, instrument, "AL_DIA", TODAY, 40)
    bars, provider = _bars_for(instrument.id, 300)
    assert (provider, bars[-1]["date"], len(bars)) == ("AL_DIA", TODAY, 40)
    assert _bulk_bars_for([instrument.id], 300)[instrument.id] == (bars, provider)


def test_entre_proveedores_al_dia_gana_el_de_mas_historial_y_pocas_velas_no_desplazan(instrument):
    closes(DailyClose, instrument, "LARGO", TODAY - timedelta(days=3), 100)
    closes(DailyClose, instrument, "CORTO", TODAY, 40)
    assert _bars_for(instrument.id, 300)[1] == "LARGO"  # un puente no lo vuelve atrasado
    closes(DailyClose, instrument, "SUELTO", TODAY + timedelta(days=30), 1)
    assert _bars_for(instrument.id, 300)[1] == "LARGO"


def test_los_cierres_mas_nuevos_del_mismo_proveedor_no_se_pierden(instrument):
    closes(TechnicalClose, instrument, "UNO", TODAY - timedelta(days=10), 30, close=11)
    closes(DailyClose, instrument, "UNO", TODAY, 40, close=10)
    bars, _ = _bars_for(instrument.id, 300)
    assert bars[-1]["date"] == TODAY
    assert {b["close"] for b in bars if b["date"] <= TODAY - timedelta(days=10)} == {11}  # manda Técnico


@pytest.fixture
def client(db):
    user = get_user_model().objects.create_user("demo", password="x")
    api = APIClient()
    api.force_authenticate(user)
    api.user = user
    return api


def test_una_emisora_de_investigacion_no_tiene_precios_por_api(client, instrument):
    instrument.research_only = True
    instrument.save()
    record_price(instrument, D(10), "GBM_REPORT", datetime(2026, 12, 1, tzinfo=UTC))
    assert client.get(f"/api/v1/market/prices?instrument={instrument.id}").status_code == 404
    body = {"instrument": instrument.id, "price": "12", "observed_at": "2026-12-02T00:00:00Z"}
    assert client.post("/api/v1/market/prices", body, format="json").status_code == 400


def test_al_comprarla_deja_de_estar_oculta(client, instrument):
    instrument.research_only = True
    instrument.save()
    account = InvestmentAccount.objects.create(owner=client.user, name="GBM", broker="GBM_USA")
    record_buy(
        account=account, instrument=instrument, quantity=D(1), price=D(10),
        executed_at=datetime(2026, 12, 1, tzinfo=UTC),
    )  # fmt: skip
    instrument.refresh_from_db()
    assert not instrument.research_only


def test_leer_solo_cierres_recientes_da_los_mismos_cierres(instrument):
    """Split 2:1: las velas viejas conservan el cierre anterior y traen el ajustado. Recortar no cambia el factor."""
    for n in range(80):
        old = n >= 40
        DailyClose.objects.create(
            instrument=instrument, provider="YAHOO", date=TODAY - timedelta(days=n),
            close=100 if old else 50, adj_close=50, volume=10,
        )  # fmt: skip
    closes(TechnicalClose, instrument, "OTRO", TODAY, 35, close=7)
    since = TODAY - timedelta(days=60)
    full, provider = _bulk_bars_for([instrument.id], 300, prefer_technical=False)[instrument.id]
    short, same = _bulk_bars_for([instrument.id], 300, prefer_technical=False, since=since, closes_only=True)[
        instrument.id
    ]
    assert provider == same == "YAHOO" and len(short) == 61
    keys = ("date", "close", "split_factor")
    assert short == [{k: b[k] for k in keys if k in b} for b in full if b["date"] >= since]
    assert short[0]["close"] == 50 and short[0]["split_factor"] == 0.5


@pytest.mark.django_db
def test_leer_velas_en_bloque_no_crece_con_las_emisoras(django_assert_num_queries):
    ids = []
    for n, largo in enumerate((40, 90, 5)):
        ins = Instrument.objects.create(name=f"Bloque {n}", currency="USD")
        for d in range(largo):
            DailyClose.objects.create(
                instrument=ins, provider="YAHOO", date=date(2026, 1, 1) + timedelta(days=d),
                close=D(10 + n), currency="USD",
            )  # fmt: skip
        ids.append(ins.id)
    with django_assert_num_queries(4):
        got = _bulk_bars_for(ids, 30)
    # cada emisora se corta por sus propias fechas, no por la más antigua del bloque
    assert [len(got[i][0]) for i in ids] == [30, 30, 5]
    assert got[ids[1]][0][-1]["date"] == date(2026, 3, 31)
    assert _bulk_bars_for([], 30) == {}
