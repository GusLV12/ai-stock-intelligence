"""Ganancia por emisora y concentración, por MCP y en el asistente. Datos ficticios."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model

from modules.accounts.models import InvestmentAccount
from modules.assistant.agent import suggest_tool
from modules.assistant.toolkit import execute_tool, to_model_text
from modules.instruments.models import Instrument, InstrumentIdentifier
from modules.portfolio.results import stock_results
from modules.portfolio.services import record_buy, record_sell
from modules.pricing.services import record_price

from . import tools
from .services import McpError, create_credential

T0 = datetime(2026, 1, 5, 18, tzinfo=UTC)


@pytest.fixture
def world(db):
    """AAA: compra 4 a 100, vende 1 a 130 y hoy vale 150. BBB: compra 1 a 50, vale 40 y está en otra cuenta."""
    user = get_user_model().objects.create_user("ana")
    a1, a2 = (InvestmentAccount.objects.create(owner=user, name=n, broker="GBM_USA") for n in ("Uno", "Dos"))
    for ticker, account, quantity, cost, price in (("NVDA", a1, 4, 100, 150), ("MCD", a2, 1, 50, 40)):
        ins = Instrument.objects.create(asset_class="STOCK", name=ticker, quantity_scale=8)
        InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value=ticker)
        record_buy(account=account, instrument=ins, quantity=D(quantity), price=D(cost), executed_at=T0)
        if ticker == "NVDA":
            record_sell(
                account=account,
                instrument=ins,
                quantity=D(1),
                price=D(130),
                executed_at=T0 + timedelta(days=9),
            )
        record_price(ins, D(price), "MANUAL", datetime.now(UTC) - timedelta(hours=1))
    return user, a1, a2


def key(user, *accounts):
    return create_credential(user, "c", ["portfolio:read"], list(accounts))[0]


def test_la_ganancia_es_la_de_la_app_y_exige_todas_las_cuentas(world):
    user, a1, a2 = world
    usd = tools.portfolio_results(key(user, a1, a2))["by_currency"]["USD"]
    assert usd["totals"] == stock_results(user)["USD"]["totals"]
    assert [(r["ticker"], r["total"]) for r in usd["rows"]] == [("NVDA", "180.00"), ("MCD", "-10.00")]
    with pytest.raises(McpError, match="todas tus cuentas"):
        tools.portfolio_results(key(user, a1))


def test_la_concentracion_solo_ve_las_cuentas_autorizadas(world):
    user, a1, a2 = world
    one = tools.portfolio_exposure(key(user, a1))
    assert [p["ticker"] for p in one["positions"]] == ["NVDA"] and D(one["total_value_usd"]) == 450
    assert "MCD" not in str(one)
    both = tools.portfolio_exposure(key(user, a1, a2))
    assert D(both["total_value_usd"]) == 490 and len(both["by_industry"]) == 2
    assert "breaches" not in both and "policy" not in both


def test_el_asistente_recibe_las_mismas_cifras_en_texto_corto(world):
    user, *_ = world
    text = to_model_text(execute_tool(user, "portfolio_results", {}), "portfolio_results")
    assert "Ganancia o pérdida total: 170.00 USD" in text and "- NVDA: 180.00 USD" in text
    assert "La que menos: MCD, -10.00 USD" in text and "en ventas: 30.00 USD" in text
    text = to_model_text(execute_tool(user, "portfolio_exposure", {}), "portfolio_exposure")
    assert "91.8 % (NVDA)" in text and "Las que más pesan: NVDA 91.8 %, MCD 8.2 %" in text


@pytest.mark.django_db
def test_sin_datos_lo_dice():
    user = get_user_model().objects.create_user("vacia")
    InvestmentAccount.objects.create(owner=user, name="Uno", broker="GBM_USA")
    assert "no tiene compras" in to_model_text(
        execute_tool(user, "portfolio_results", {}), "portfolio_results"
    )
    assert "No hay posiciones" in to_model_text(
        execute_tool(user, "portfolio_exposure", {}), "portfolio_exposure"
    )


@pytest.mark.parametrize(
    ("question", "tool"),
    [
        ("¿Cuánto he ganado desde que invierto?", "portfolio_results"),
        ("¿Cuánto llevo perdido con NVDA?", "portfolio_results"),
        ("¿Voy ganando al S&P 500?", "portfolio_results"),
        ("¿Cuánto dinero he metido?", "portfolio_results"),
        ("¿Cuánto gané con cada acción?", "portfolio_results"),
        ("¿En qué sector tengo más dinero?", "portfolio_exposure"),
        ("¿Está muy concentrado mi portafolio?", "portfolio_exposure"),
        # Lo que ya respondían las otras no cambia
        ("¿Cuánto he ganado en dividendos?", "portfolio_summary"),
        ("¿Cuánto vale mi portafolio?", "portfolio_summary"),
        ("¿Qué vendí en noviembre?", "get_transactions"),
        ("¿Qué posiciones tengo?", "list_positions"),
        ("¿Debo vender lo que he perdido?", None),
    ],
)
def test_que_consulta_responde_cada_pregunta(question, tool):
    assert suggest_tool(question) == tool


def test_el_texto_dice_lo_estimado_y_si_va_arriba_o_abajo_del_indice():
    row = {"total": "5.00", "estimated": False}
    found = {
        "totals": {"total": "10.00", "realized": "0.00", "unrealized": "10.00", "dividends": "0.00", "compared": "10.00", "index": "9.00", "versus": "1.00"},
        "fund": {"ticker": "VOO", "as_of": "2026-12-23", "reason": None},
        "money": {"invested": "100.00", "unrecorded": "20.00", "gain_pct": "10.00"}, "price_at": "2026-12-24T20:00:00+00:00", "unpriced": [],
        "rows": [{**row, "ticker": "AAA", "versus": "3.00"}, {**row, "ticker": "BBB", "versus": "-2.00", "estimated": True}],
    }  # fmt: skip
    text = to_model_text({"ok": True, "data": {"by_currency": {"USD": found}}}, "portfolio_results")
    assert "Incluye 20.00 USD estimados" in text and "es del 2026-12-24" in text
    assert "los dos al cierre del 2026-12-23: tus acciones 10.00 USD" in text
    assert "- AAA: 5.00 USD; 3.00 USD más que el S&P 500" in text
    assert "- BBB: 5.00 USD; 2.00 USD menos que el S&P 500 (con datos estimados)" in text
    assert "Superan al S&P 500 1 de 2 emisoras" in text


def test_el_texto_dice_si_falta_registrar_un_split():
    totals = {"total": None, "realized": "0.00", "unrealized": None, "dividends": "0.00", "versus": None}
    reason = "hubo un split el 06/07/2026 que falta registrar en tu libro"
    found = {
        "totals": totals, "money": None, "price_at": None, "rows": [], "unpriced": [],
        "splits": [{"ticker": "AAA", "reason": reason}],
    }  # fmt: skip
    text = to_model_text({"ok": True, "data": {"by_currency": {"USD": found}}}, "portfolio_results")
    assert f"Ganancia total en USD: no disponible; AAA: {reason}." in text and "falta el precio" not in text
