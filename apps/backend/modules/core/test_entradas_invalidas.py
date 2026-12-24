"""Entradas inválidas responden 4xx, nunca 500 (hallazgos de docs/qa/auditoria-modulos.md). Datos ficticios."""

from datetime import date, timedelta
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient

from modules.accounts.models import InvestmentAccount
from modules.instruments.models import Instrument, InstrumentIdentifier
from modules.portfolio.services import record_buy
from modules.pricing.history_models import DailyClose


@pytest.fixture
def client(db):
    user = get_user_model().objects.create_user("entradas", password="x")
    account = InvestmentAccount.objects.create(owner=user, name="GBM", broker="GBM_USA")
    ins = Instrument.objects.create(asset_class="STOCK", name="AAA", quantity_scale=8)
    InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value="AAA")
    record_buy(
        account=account, instrument=ins, quantity=D(2), price=D(10),
        executed_at=timezone.now() - timedelta(days=9),
    )  # fmt: skip
    for i in range(40):  # cierres sin máximo, mínimo ni volumen
        DailyClose.objects.create(
            instrument=ins,
            date=date(2026, 1, 1) + timedelta(days=i),
            close=D(10),
            currency="USD",
            provider="E2E",
        )
    api = APIClient(raise_request_exception=False)
    api.force_authenticate(user)
    return api


def test_liquidez_sin_volumen_ni_maximos_dice_que_no_es_evaluable(client):
    res = client.get("/api/v1/technical/liquidity/portfolio")
    assert res.status_code == 200
    assert res.json()["summary"]["not_evaluable"] == ["AAA"]
    one = client.get("/api/v1/technical/liquidity?ticker=AAA")
    assert one.status_code == 200 and one.json()["evaluable"] is False


@pytest.mark.parametrize(
    "path",
    [
        "auth/login", "market/prices", "market/fx", "market/fx/historical-fix", "quant/universe",
        "technical/market-history", "technical/watchlist",
    ],
)  # fmt: skip
@pytest.mark.parametrize("body", [[], [1], "texto"])
def test_un_cuerpo_que_no_es_objeto_se_rechaza(client, path, body):
    res = client.post(f"/api/v1/{path}", body, format="json")
    assert 400 <= res.status_code < 500


def test_el_inicio_de_sesion_sin_sesion_tampoco_falla(db):
    res = APIClient(raise_request_exception=False).post("/api/v1/auth/login", [], format="json")
    assert res.status_code in (400, 403)


@pytest.mark.parametrize(
    "path",
    [
        "portfolio/transactions", "portfolio/positions", "portfolio/summary", "exports",
        "imports/pending-sales",
    ],
)  # fmt: skip
@pytest.mark.parametrize("value", ["abc", "-1", "9" * 40, "1e9"])
def test_cuenta_que_no_es_un_numero(client, path, value):
    assert 400 <= client.get(f"/api/v1/{path}?account={value}").status_code < 500


@pytest.mark.parametrize("value", ["abc", [], {"a": 1}, True, "9" * 40])
def test_identificadores_invalidos_en_el_cuerpo(client, value):
    cases = [
        ("market/prices", {"instrument": value, "price": "1"}),
        ("valuations/fair-value", {"instrument": value}),
        ("valuations/fair-value/preview", {"instrument": value}),
        (
            "portfolio/theses",
            {"instrument": value, "strategy": "VALUE", "thesis": "x", "valuation_id": value},
        ),
    ]
    for path, body in cases:
        status = client.post(f"/api/v1/{path}", body, format="json").status_code
        assert 400 <= status < 500, (path, status)


@pytest.mark.parametrize("value", ["abc", "9" * 40])
def test_precio_por_instrumento_invalido(client, value):
    assert 400 <= client.get(f"/api/v1/market/prices?instrument={value}").status_code < 500


@pytest.mark.parametrize("value", [True, 1, "abc", {"a": 1}, [1], [{"target": 1}]])
def test_escenarios_con_tipos_inesperados(client, value):
    res = client.post("/api/v1/portfolio/scenarios", {"shocks": value}, format="json")
    assert 400 <= res.status_code < 500


@pytest.mark.parametrize("big,small", [("1e999999", "1e-999999"), ("1e18", "1e-12")])
def test_numeros_desmesurados_no_dan_error_interno(client, big, small):
    dcf = {"fcff_base": big, "wacc": "0.10", "terminal_growth": "0.02", "years": 5, "net_debt": 0, "diluted_shares": small}  # fmt: skip
    cases = [
        ("calculators/cagr", {"mode": "historical", "initial": small, "final": big, "years": 1}),
        (
            "calculators/cagr",
            {"mode": "historical", "initial": small, "final": big, "start_date": "2026-01-01", "end_date": "2026-01-02"},
        ),
        ("calculators/target-buy-price", {"future_value": big, "years": 50, "target_return": "-0.4"}),
        ("valuations/dcf", {**dcf, "growth": "4"}),
        (
            "valuations/fair-value/preview",
            {"instrument_class": "STOCK", "market_price": small, "dcf": {**dcf, "growth": "4"}},
        ),
        ("valuations/reverse-dcf", {**dcf, "price": big}),
    ]  # fmt: skip
    for path, body in cases:
        res = client.post(f"/api/v1/{path}", body, format="json")
        assert res.status_code < 500, (path, res.status_code)


HUGE = "9" * 400


def test_un_numero_gigante_se_rechaza_sin_fallar(client):
    alert = {"ticker": "AAA", "instrument_id": HUGE, "kind": "PRICE_ABOVE", "level": "1"}
    assert client.post("/api/v1/technical/alerts", alert, format="json").status_code == 400
    for field in ("seed", "capital"):
        res = client.post("/api/v1/quant/experiments", {field: int(HUGE)}, format="json")
        assert res.status_code == 400 and field in res.json()
    for path in ("drawings", "chart-events"):
        assert client.get(f"/api/v1/technical/{path}?instrument_id={HUGE[:20]}").status_code == 400
    assert client.get(f"/api/v1/technical/analyze?ticker=AAA&instrument_id={HUGE[:20]}").status_code == 400
