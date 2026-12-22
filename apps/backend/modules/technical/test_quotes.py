"""Un solo «último precio guardado» para ficha, múltiplos, screener y paper (datos ficticios)."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient

from modules.accounts.models import InvestmentAccount
from modules.fundamentals import multiples_api
from modules.fundamentals.multiples import price_of
from modules.fundamentals.screener import _price_for
from modules.instruments.models import Instrument, InstrumentIdentifier
from modules.intelligence import thesis_api
from modules.paper import services as paper
from modules.portfolio.services import record_buy
from modules.pricing.history_models import DailyClose
from modules.pricing.services import record_price

from .models import TechnicalClose

FRIDAY = datetime(2026, 3, 6, 21, 9, tzinfo=UTC)


def close(model, ins, day, price):
    return model.objects.create(instrument=ins, date=day, close=D(price), currency="USD", provider="P")


@pytest.fixture
def ins(db):
    ins = Instrument.objects.create(asset_class="STOCK", name="Ficticia", quantity_scale=2)
    InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value="AAA")
    return ins


def test_el_cierre_de_tecnico_mas_nuevo_gana_al_precio_del_reporte(ins):
    record_price(ins, D(100), "GBM_REPORT", FRIDAY)
    close(DailyClose, ins, date(2026, 1, 2), 80)
    close(TechnicalClose, ins, date(2026, 3, 9), 110)
    assert price_of(ins) == (D(110), "USD", date(2026, 3, 9), "P")
    assert _price_for(ins, None)[:2] == (D(110), "P")
    price, source = paper.reference_price(ins, datetime(2026, 3, 10, 15, tzinfo=UTC))
    assert price == 110 and source["kind"] == "TechnicalClose" and source["age_days"] < 1


def test_un_precio_posterior_al_cierre_sigue_mandando(ins):
    close(TechnicalClose, ins, date(2026, 3, 6), 99)
    record_price(ins, D(100), "GBM_REPORT", FRIDAY)
    assert price_of(ins)[0] == 100


def test_un_precio_de_media_sesion_no_tapa_el_cierre_de_ese_dia(ins):
    record_price(ins, D(90), "YAHOO_UNOFFICIAL", datetime(2026, 3, 6, 15, tzinfo=UTC))
    close(TechnicalClose, ins, date(2026, 3, 6), 99)
    assert price_of(ins)[0] == 99


def test_la_fecha_del_precio_es_la_de_mexico(ins):
    record_price(ins, D(100), "MANUAL", datetime(2026, 3, 7, 2, tzinfo=UTC))  # viernes 20:00 en México
    assert price_of(ins)[2] == date(2026, 3, 6)


def test_la_curva_de_paper_usa_los_cierres_de_tecnico(ins):
    now = timezone.now()
    user = get_user_model().objects.create_user("ana", password="x")
    record_price(ins, D(100), "MANUAL", now - timedelta(hours=2))
    account = paper.create_account(user, "Práctica", D(10_000), {"slippage_bps": "0"})
    assert paper.place_order(account, ins, "BUY", D(10), now=now).status == "FILLED"
    day = now.astimezone(UTC).date() + timedelta(days=1)
    close(TechnicalClose, ins, day, 120)
    assert paper.equity_curve(account)[-1] == {"date": day, "equity": D(10_200)}


def test_dos_emisoras_en_cartera_con_el_mismo_simbolo_no_rompen_los_multiplos(ins):
    twin = Instrument.objects.create(asset_class="STOCK", name="Otra bolsa", quantity_scale=2)
    InstrumentIdentifier.objects.create(instrument=twin, kind="TICKER", value="AAA")
    user = get_user_model().objects.create_user("ana", password="x")
    account = InvestmentAccount.objects.create(owner=user, name="MP", broker="MERCADO_PAGO")
    for one in (ins, twin):
        record_buy(account=account, instrument=one, quantity=D(1), price=D(1), executed_at=FRIDAY)
    assert [ticker for ticker, _ in multiples_api._held(user)] == ["AAA", "AAA"]


@pytest.fixture
def client(ins):
    record_price(ins, D(90), "YAHOO_UNOFFICIAL", FRIDAY)
    close(TechnicalClose, ins, date(2026, 3, 9), 100)
    c = APIClient()
    c.force_authenticate(get_user_model().objects.create_user("ana", password="x"))
    return c


def test_fair_value_calcula_con_el_mismo_precio_que_muestra(client, ins):
    shown = client.get(f"/api/v1/market/prices?instrument={ins.id}").json()
    assert (shown["price"], shown["provider"], shown["instrument"]) == ("100", "P", ins.id)  # nunca «1E+2»
    dcf = {"fcff_base": 100, "growth": 0, "years": 5, "wacc": "0.10", "terminal_growth": 0, "net_debt": 0, "diluted_shares": 10}  # fmt: skip
    body = {
        "instrument": ins.id,
        "dcf": dcf,
        "expected_price_observed_at": shown["observed_at"],
        "expected_market_price": shown["price"],
        "expected_price_provider": shown["provider"],
    }
    r = client.post("/api/v1/valuations/fair-value/preview", body, format="json")
    assert r.status_code == 200, r.content
    assert D(r.json()["market_price"]) == 100 and r.json()["price_source"]["provider"] == "P"


def test_la_tesis_guarda_el_cierre_mas_reciente(client, ins):
    price, source = thesis_api._price_for(ins)
    assert price == 100 and source["provider"] == "P"


def test_la_alerta_de_precio_mira_el_cierre_mas_reciente(client, ins):
    body = {"instrument_id": ins.id, "ticker": "AAA", "kind": "PRICE_ABOVE", "threshold": "95"}
    assert client.post("/api/v1/technical/alerts", body, format="json").status_code == 201
    (fired,) = client.post("/api/v1/technical/alerts/evaluate").json()["triggered"]
    assert fired["triggered_detail"]["price"] == "100" and fired["triggered_detail"]["provider"] == "P"
