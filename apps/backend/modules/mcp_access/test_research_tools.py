"""Ficha y Fair Value por MCP: mismas cifras que la app, sin guardar nada y sin delatar la cartera."""

import json
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from modules.accounts.models import InvestmentAccount
from modules.instruments.models import Instrument, InstrumentIdentifier
from modules.portfolio.services import record_buy
from modules.pricing.history_models import DailyClose
from modules.pricing.services import record_price
from modules.valuations.models import Valuation

from . import research_tools
from .models import McpAuditLog
from .services import McpError, McpPermissionError, create_credential, run_tool

BANK = {"book_value": "10", "roe": "0.2", "cost_of_equity": "0.1", "payout": "0.5", "years": 5}


def _instrument(ticker, asset_class="STOCK"):
    ins = Instrument.objects.create(asset_class=asset_class, name=f"{ticker} Inc", quantity_scale=8)
    InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value=ticker)
    return ins


@pytest.fixture
def mundo(db):
    user = get_user_model().objects.create_user("ana", password="x")
    account = InvestmentAccount.objects.create(owner=user, name="GBM", broker="GBM_USA")
    ins = _instrument("AAA")
    today = date.today()
    DailyClose.objects.bulk_create(
        DailyClose(instrument=ins, date=today - timedelta(days=260 - i), close=D(100 + i % 7), currency="USD", provider="Y")
        for i in range(260)
    )  # fmt: skip
    record_price(ins, D(150), "GBM_REPORT", datetime.now(UTC) - timedelta(hours=1))
    cred, key = create_credential(user, "r", ["research:read"], [account])
    return user, account, ins, cred, key


def test_la_ficha_reune_lo_guardado_y_se_puede_serializar(mundo):
    r = research_tools.analyze_stock(mundo[3], " aaa ")
    assert r["ticker"] == "AAA" and r["name"] == "AAA Inc"
    assert D(r["price"]["value"]) == 150 and r["price"]["date"] and r["price"]["currency"] == "USD"
    for part in ("range_52_weeks", "trend", "performance", "multiples", "peers", "annual_results",
                 "fair_value_inputs", "last_saved_valuation"):  # fmt: skip
        assert part in r
    assert "recomendación" in r["disclaimer_mcp"]
    json.dumps(r, allow_nan=False)


def test_no_delata_si_la_emisora_esta_en_la_cartera(mundo):
    _, account, ins, cred, _ = mundo
    before = research_tools.analyze_stock(cred, "AAA")
    record_buy(account=account, instrument=ins, quantity=D(3), price=D(90), executed_at=datetime.now(UTC) - timedelta(days=9))  # fmt: skip
    after = research_tools.analyze_stock(cred, "AAA")
    assert before == after
    value = research_tools.calculate_fair_value(cred, {"sector_kind": "bank", "residual": BANK}, "AAA")
    for out in (after, value):
        raw = json.dumps(out)
        assert "GBM" not in raw and "break_even" not in raw and "average_cost" not in raw
    assert value["price_source"]["provider"] == research_tools.RECORDED


def test_la_ultima_valuacion_es_solo_la_del_dueno_de_la_clave(mundo):
    _, _, ins, cred, _ = mundo
    other = get_user_model().objects.create_user("beto", password="x")
    body = {"instrument": ins.id, "sector_kind": "bank", "residual": BANK}
    clients = {}
    for name, owner in (("beto", other), ("ana", mundo[0])):
        clients[name] = APIClient()
        clients[name].force_authenticate(owner)
    empty = research_tools.analyze_stock(cred, "AAA")["last_saved_valuation"]
    assert clients["beto"].post("/api/v1/valuations/fair-value", body, format="json").status_code == 201
    assert research_tools.analyze_stock(cred, "AAA")["last_saved_valuation"] == empty
    assert clients["ana"].post("/api/v1/valuations/fair-value", body, format="json").status_code == 201
    assert research_tools.analyze_stock(cred, "AAA")["last_saved_valuation"] != empty


def test_fair_value_da_lo_mismo_que_la_app_y_no_guarda(mundo):
    user, _, ins, cred, _ = mundo
    assumptions = {"sector_kind": "bank", "residual": BANK, "label": "x", "instrument": 999999}
    out = research_tools.calculate_fair_value(cred, assumptions, "AAA")
    client = APIClient()
    client.force_authenticate(user)
    app = client.post(
        "/api/v1/valuations/fair-value/preview",
        {"instrument": ins.id, "sector_kind": "bank", "residual": BANK}, format="json",
    ).json()  # fmt: skip
    assert out["central_value"] == app["central_value"] and out["market_price"] == app["market_price"]
    assert Valuation.objects.count() == 0
    assert assumptions["instrument"] == 999999  # no modifica lo recibido


def test_fair_value_sin_emisora_pide_precio_y_clase(mundo):
    cred = mundo[3]
    own = {"market_price": "20", "currency": "USD", "instrument_class": "STOCK", "sector_kind": "bank"}
    out = research_tools.calculate_fair_value(cred, own | {"residual": BANK})
    assert out["evaluable"] and "price_source" not in out
    with pytest.raises(McpError, match="market_price"):
        research_tools.calculate_fair_value(cred, {"instrument_class": "STOCK", "residual": BANK})


def test_entradas_invalidas_son_error_controlado(mundo):
    cred = mundo[3]
    for bad in ("", "  ", "ZZZ", "A" * 21, None, 5):
        with pytest.raises(McpError):
            research_tools.analyze_stock(cred, bad)
    for bad in (
        {},
        [],
        "x",
        None,
        {"relative": [1]},
        {"residual": "x"},
        {"dcf": {}},
        {"label": "x" * 21_000},
    ):
        with pytest.raises(McpError):
            research_tools.calculate_fair_value(cred, bad, "AAA")
    with pytest.raises(McpError):
        research_tools.calculate_fair_value(cred, {"residual": BANK}, "ZZZ")


def test_sin_precio_ni_historial_responde_sin_inventar(mundo):
    _instrument("SIN")
    r = research_tools.analyze_stock(mundo[3], "SIN")
    assert r["price"] is None and r["range_52_weeks"]["reason"]
    json.dumps(r, allow_nan=False)
    with pytest.raises(McpError, match="precio"):
        research_tools.calculate_fair_value(mundo[3], {"residual": BANK}, "SIN")


def test_exigen_su_permiso_y_se_auditan(mundo):
    user, account, _, _, key = mundo
    _, other = create_credential(user, "p", ["portfolio:read"], [account])
    for name, params in (
        ("analyze_stock", {"ticker": "AAA"}),
        ("calculate_fair_value", {"assumptions": {"sector_kind": "bank", "residual": BANK}, "ticker": "AAA"}),
    ):
        fn = getattr(research_tools, name)
        with pytest.raises(McpPermissionError, match="research:read"):
            run_tool(other, name, "research:read", fn, params)
        assert run_tool(key, name, "research:read", fn, params)["disclaimer_mcp"]
        assert set(McpAuditLog.objects.filter(tool=name).values_list("status", flat=True)) == {"ok", "denied"}
