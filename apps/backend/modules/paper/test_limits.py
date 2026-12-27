from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from modules.instruments.models import Instrument, InstrumentIdentifier
from modules.pricing.history_models import DailyClose
from modules.pricing.services import record_price
from modules.quant.models import QuantExperiment

from . import engine
from . import services as svc
from .models import PaperAccount, PaperJournalEntry, PaperOrder

YESTERDAY = datetime(2026, 11, 10, 18, 0, tzinfo=UTC)
NOW = YESTERDAY + timedelta(days=1)


NONE = dict.fromkeys(svc.LIMITS)


def make(ticker, price, at=YESTERDAY):
    ins = Instrument.objects.create(asset_class="STOCK", name=ticker, quantity_scale=2)
    InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value=ticker)
    record_price(ins, D(price), "MANUAL", at - timedelta(hours=2))
    return ins


def account(user, **config):
    acc = svc.create_account(
        user, "Práctica", D(10_000), {"slippage_bps": "0", "max_position_pct": "1", **config}
    )
    PaperAccount.objects.filter(pk=acc.pk).update(created_at=YESTERDAY - timedelta(days=1))
    return PaperAccount.objects.get(pk=acc.pk)


def trade(acc, ins, qty, side="BUY", now=NOW, **kw):
    return svc.place_order(acc, ins, side, D(qty), now=now, **kw)


@pytest.fixture
def user(db):
    return get_user_model().objects.create_user("ana", password="x")


@pytest.fixture
def losing(user):
    """Ayer compró 50 AAA a 100; hoy valen `price` cada una."""

    def build(price, **config):
        aaa, bbb = make("AAA", 100), make("BBB", 10, NOW)
        acc = account(user, **config)
        assert trade(acc, aaa, 50, now=YESTERDAY).status == "FILLED"
        record_price(aaa, D(price), "MANUAL", NOW - timedelta(minutes=5))
        return acc, aaa, bbb

    return build


def test_al_llegar_al_maximo_del_dia_solo_se_puede_vender(losing):
    acc, aaa, bbb = losing(96, max_daily_loss_pct="0.02")  # 50 × 4 = 200 de 10 000: justo 2 %
    day = svc.day_result(acc, NOW)
    assert (day.start, day.now, day.reason) == (D(10_000), D(9_800), None) and day.loss_pct == D("0.02")
    assert day.since == date(2026, 11, 10)  # contra qué día se compara
    assert set(svc.equity_curve(acc)[-1]) == {"date", "equity"}
    o = trade(acc, bbb, 1)
    assert o.status == "REJECTED" and "límite de pérdida diaria" in o.reason and "2.00%" in o.reason
    assert trade(acc, aaa, 50, "SELL").status == "FILLED"
    assert trade(acc, bbb, 1).status == "REJECTED"  # vender no borra la pérdida del día


def test_antes_del_maximo_se_puede_comprar_y_sin_limite_nada_cambia(losing):
    acc, _, bbb = losing(97, max_daily_loss_pct="0.02")  # 1.5 %
    assert trade(acc, bbb, 1).status == "FILLED"
    free = svc.set_limits(acc, {"max_daily_loss_pct": None, "max_open_positions": None})
    record_price(InstrumentIdentifier.objects.get(value="AAA").instrument, D(60), "MANUAL", NOW)
    assert trade(free, bbb, 1).status == "FILLED"


def test_al_dia_siguiente_la_cuenta_empieza_de_nuevo(losing):
    acc, aaa, bbb = losing(90, max_daily_loss_pct="0.02")
    assert trade(acc, bbb, 1).status == "REJECTED"
    DailyClose.objects.create(
        instrument=aaa, date=date(2026, 11, 11), close=D(90), provider="X", currency="USD"
    )
    tomorrow = NOW + timedelta(days=1)
    assert svc.day_result(acc, tomorrow).loss_pct == 0
    assert trade(acc, bbb, 1, now=tomorrow).status == "FILLED"


def test_el_dia_cambia_a_medianoche_de_mexico_no_en_utc(losing):
    acc, *_ = losing(90, max_daily_loss_pct="0.02")
    night = datetime(2026, 11, 12, 3, 0, tzinfo=UTC)  # 9 p.m. del 11 en México
    assert svc.day_result(acc, night).loss_pct == D("0.05")


def test_las_comisiones_del_dia_cuentan_como_perdida(user):
    aaa = make("AAA", 100, NOW)
    acc = account(user, commission_min="100", max_daily_loss_pct="0.01")
    assert trade(acc, aaa, 1).status == "FILLED"  # 100 de comisión: 1 %
    assert trade(acc, aaa, 1).status == "REJECTED"


def test_si_no_se_puede_medir_la_perdida_no_se_compra_y_dice_por_que(losing):
    acc, aaa, bbb = losing(100, max_daily_loss_pct="0.02")
    later = NOW + timedelta(days=9)
    record_price(bbb, D(10), "MANUAL", later)
    o = trade(acc, bbb, 1, now=later)  # AAA tiene un precio de hace 9 días
    assert o.status == "REJECTED" and "no se puede medir" in o.reason and "AAA" in o.reason
    record_price(
        aaa, D(90), "MANUAL", later
    )  # hoy hay precio, pero el anterior es viejo: no es la pérdida de un día
    assert "AAA" in svc.day_result(acc, later).reason
    assert svc.limits_status(acc, later)["day_change"] is None
    assert trade(acc, aaa, 50, "SELL", now=later).status == "FILLED"


def test_un_posible_split_no_se_toma_como_perdida(losing):
    acc, aaa, bbb = losing(100, max_daily_loss_pct="0.02")
    DailyClose.objects.create(
        instrument=aaa, date=date(2026, 11, 10), close=D(100), provider="X", currency="USD"
    )
    record_price(aaa, D(50), "MANUAL", NOW)
    assert "AAA" in trade(acc, bbb, 1).reason


def test_el_maximo_de_posiciones_frena_solo_emisoras_nuevas(user):
    a, b, c = (make(t, 10, NOW) for t in ("AAA", "BBB", "CCC"))
    acc = account(user, max_open_positions="2")
    assert [trade(acc, i, 1).status for i in (a, b)] == ["FILLED", "FILLED"]
    o = trade(acc, c, 1)
    assert o.status == "REJECTED" and "2 posiciones" in o.reason
    assert trade(acc, a, 1).status == "FILLED"  # aumentar no abre otra
    assert trade(acc, b, "0.5", "SELL").status == "FILLED" and trade(acc, c, 1).status == "REJECTED"
    assert trade(acc, b, "0.5", "SELL").status == "FILLED" and trade(acc, c, 1).status == "FILLED"


def test_una_orden_limitada_respeta_los_limites_al_ejecutarse(user):
    a, b = make("AAA", 10, NOW), make("BBB", 10, NOW)
    acc = account(user, max_open_positions="1")
    waiting = trade(acc, b, 1, order_type="LIMIT", limit_price=D(9))
    assert waiting.status == "PENDING" and trade(acc, a, 1).status == "FILLED"
    record_price(b, D(8), "MANUAL", NOW)
    assert svc.process_pending(acc, NOW)["rejected"] == [waiting.id]
    assert "posiciones" in PaperOrder.objects.get(pk=waiting.id).reason


def test_la_propuesta_avisa_si_no_cabe(user):
    a, b = make("AAA", 10, NOW), make("BBB", 10, NOW)
    acc = account(user, max_open_positions="1")
    exp = QuantExperiment(
        id=1, verdict="NO_PROMOVIDO", result={"latest_scores": [{"instrument": a.id}, {"instrument": b.id}]}
    )
    assert any("tu máximo es 1" in w for w in svc.propose_from_experiment(acc, exp, 2, now=NOW)["warnings"])
    assert not any("máximo" in w for w in svc.propose_from_experiment(acc, exp, 1, now=NOW)["warnings"])


def test_la_propuesta_cabe_en_lo_invertido_y_avisa_del_sector(user):
    a, b = make("AMD", 10, NOW), make("NVDA", 10, NOW)
    exp = QuantExperiment(
        id=1, verdict="NO_PROMOVIDO", result={"latest_scores": [{"instrument": a.id}, {"instrument": b.id}]}
    )
    acc = account(user, max_invested_pct="0.5", max_sector_pct="0.4")
    out = svc.propose_from_experiment(acc, exp, 2, now=NOW)
    assert any("Semiconductores" in w and "40.00%" in w for w in out["warnings"])
    svc.set_limits(acc, {"max_sector_pct": None})
    acc.refresh_from_db()
    out = svc.propose_from_experiment(acc, exp, 2, now=NOW)
    assert not any("sector" in w for w in out["warnings"]) and len(out["proposals"]) == 2
    for p, ins in zip(out["proposals"], (a, b), strict=True):
        assert trade(acc, ins, p["quantity"]).status == "FILLED"


def test_reglas_sin_limites_por_defecto():
    rules = engine.Rules.from_config({})
    assert rules.max_daily_loss_pct is None and rules.max_open_positions is None
    assert engine.loss_block(engine.Day(D(100), D(1)), rules) is None


@pytest.fixture
def client(user):
    c = APIClient()
    c.force_authenticate(user)
    return c


def test_los_limites_se_guardan_se_quitan_y_quedan_en_el_diario(client, user):
    acc = account(user)
    url = f"/api/v1/paper/accounts/{acc.id}/limits"
    r = client.put(
        url,
        {**NONE, "max_position_pct": "1", "max_daily_loss_pct": "0.025", "max_open_positions": "5"},
        format="json",
    )
    assert r.status_code == 200
    assert (r.json()["max_daily_loss_pct"], r.json()["max_open_positions"]) == ("0.025000", 5)
    client.put(
        url,
        {**NONE, "max_position_pct": 1, "max_daily_loss_pct": "0.0250", "max_open_positions": 5},
        format="json",
    )  # igual: no repite
    entry = PaperJournalEntry.objects.get(account=acc)
    assert (
        "Ahora: pérdida diaria 2.5 %, posiciones abiertas 5, dinero invertido sin límite, por sector sin límite, por emisora 100 %, "
        "pérdida por operación sin límite, comprar desde sin límite, comprar hasta sin límite." in entry.text
    )
    acc.refresh_from_db()
    assert acc.config == {
        "slippage_bps": "0", "max_position_pct": "1", "max_daily_loss_pct": "0.025", "max_open_positions": "5",
    }  # fmt: skip
    r = client.put(url, {**NONE, "max_daily_loss_pct": ""}, format="json")
    assert r.json()["max_daily_loss_pct"] is None and PaperJournalEntry.objects.count() == 2
    limits = client.get(f"/api/v1/paper/accounts/{acc.id}").json()["limits"]
    assert limits["open_positions"] == 0 and limits["loss_blocked"] is None and not limits["positions_full"]


@pytest.mark.parametrize(
    "body",
    [
        {**NONE, "max_daily_loss_pct": "0"}, {**NONE, "max_daily_loss_pct": "1.5"},
        {**NONE, "max_daily_loss_pct": "x"}, {**NONE, "max_daily_loss_pct": "NaN"},
        {**NONE, "max_open_positions": "2.5"}, {**NONE, "max_open_positions": 0}, {**NONE, "max_open_positions": 101},
        {**NONE, "max_invested_pct": "0"}, {**NONE, "max_invested_pct": "1.01"}, {**NONE, "max_sector_pct": "-0.2"},
        {**NONE, "max_position_pct": "0"}, {**NONE, "max_trade_loss_pct": "2"},
        {**NONE, "buy_from": "08:30"}, {**NONE, "buy_until": "15:00"}, {**NONE, "buy_from": "15:00", "buy_until": "08:30"},
        {**NONE, "buy_from": "9", "buy_until": "x"}, {**NONE, "buy_from": "08:30:15", "buy_until": "15:00"},
        {**NONE, "buy_from": "08:30+01:00", "buy_until": "15:00"}, {**NONE, "buy_from": 5, "buy_until": []},
        {"max_daily_loss_pct": None, "max_open_positions": 3}, {"max_open_positions": 3}, {}, [],
    ],
)  # fmt: skip
def test_limites_invalidos_no_cambian_nada(client, user, body):
    acc = account(user, max_open_positions="4")
    assert client.put(f"/api/v1/paper/accounts/{acc.id}/limits", body, format="json").status_code == 400
    acc.refresh_from_db()
    assert acc.config["max_open_positions"] == "4" and not PaperJournalEntry.objects.exists()


def test_limites_al_crear_la_cuenta_y_cuenta_ajena(client):
    body = {
        "name": "P",
        "initial_cash": "1000",
        "config": {"max_open_positions": 3.0, "max_price_age_days": "2"},
    }
    r = client.post("/api/v1/paper/accounts", body, format="json")
    assert r.status_code == 201 and r.json()["account"]["config"]["max_open_positions"] == "3"
    body["config"] = {"max_price_age_days": 2.5}
    assert client.post("/api/v1/paper/accounts", body, format="json").status_code == 400
    other = account(get_user_model().objects.create_user("eva", password="x"))
    url = f"/api/v1/paper/accounts/{other.id}/limits"
    assert client.put(url, {**NONE, "max_open_positions": 1}, format="json").status_code == 404


def test_el_maximo_invertido_cuenta_lo_que_ya_se_tiene_a_precio_de_hoy(losing):
    acc, aaa, bbb = losing(120, max_invested_pct="0.7")  # 50 × 120 = 6 000 de 11 000
    assert trade(acc, bbb, 170).status == "FILLED"  # 7 700 de 11 000: justo 70 %
    o = trade(acc, bbb, 1)
    assert o.status == "REJECTED" and "70.09%" in o.reason and "70.00%" in o.reason
    assert trade(acc, aaa, 10, "SELL").status == "FILLED" and trade(acc, bbb, 1).status == "FILLED"


def test_el_maximo_por_sector_suma_las_emisoras_parecidas(user):
    amd, nvda, ko, other = (make(t, 100, NOW) for t in ("AMD", "NVDA", "KO", "ZZZ"))
    acc = account(user, max_sector_pct="0.3")
    assert trade(acc, amd, 20).status == "FILLED"
    o = trade(acc, nvda, 11)
    assert o.status == "REJECTED" and "31.00%" in o.reason and "Semiconductores" in o.reason
    assert trade(acc, nvda, 10).status == "FILLED"  # justo 30 %
    assert trade(acc, ko, 20).status == "FILLED"  # otro sector
    assert trade(acc, other, 35).status == "FILLED"  # sin sector asignado: no cuenta
    s = svc.limits_status(acc, NOW)
    assert s["top_sector"] == {"name": "Semiconductores", "pct": D("0.3")} and s["without_sector"] == 1
    assert s["invested_pct"] == D("0.85")


def test_una_orden_limitada_respeta_lo_invertido_y_el_sector(user):
    amd = make("AMD", 100, NOW)
    for ticker, config, words in (
        ("NVDA", {"max_invested_pct": "0.5"}, "invertido"),
        ("INTC", {"max_sector_pct": "0.5"}, "sector"),
    ):
        acc, wanted = account(user, **config), make(ticker, 100, NOW)
        waiting = trade(acc, wanted, 20, order_type="LIMIT", limit_price=D(90))
        assert waiting.status == "PENDING" and trade(acc, amd, 40).status == "FILLED"
        record_price(wanted, D(80), "MANUAL", NOW)
        assert svc.process_pending(acc, NOW)["rejected"] == [waiting.id]
        assert words in PaperOrder.objects.get(pk=waiting.id).reason


def test_sin_posiciones_ni_limites_el_estado_no_falla(user):
    s = svc.limits_status(account(user), NOW)
    assert s["invested_pct"] == 0 and s["top_sector"] is None and s["without_sector"] == 0
    assert s["max_invested_pct"] is None and s["max_sector_pct"] is None


def test_la_perdida_por_operacion_exige_un_precio_de_salida(user):
    aaa = make("AAA", 100, NOW)
    acc = account(user, max_trade_loss_pct="0.01")  # 100 de 10 000
    assert "pon un precio de salida" in trade(acc, aaa, 1).reason
    assert trade(acc, aaa, 10, stop_price=D(90)).status == "FILLED"  # 10 × 10 = justo 1 %
    o = trade(acc, aaa, 11, stop_price=D(90))
    assert o.status == "REJECTED" and "1.10%" in o.reason and "1.00%" in o.reason
    assert trade(acc, aaa, 5, "SELL").status == "FILLED"  # vender no pide salida


def test_la_perdida_por_operacion_suma_deslizamiento_y_comisiones(user):
    rules = engine.Rules.from_config({"slippage_bps": "100", "commission_min": "3"})
    # sale a 90 − 1 % = 89.10: 10 × 10.90 + 3 de ida + 3 de vuelta
    assert engine.trade_loss(D(10), D(100), D(3), D(90), rules) == D("115.0000")


def test_el_precio_de_salida_debe_quedar_debajo_de_la_compra(user):
    aaa = make("AAA", 100, NOW)
    acc = account(user)
    assert "por debajo" in trade(acc, aaa, 1, stop_price=D(100)).reason  # aunque no haya máximo
    for kw in (
        {"stop_price": D(0)}, {"stop_price": D("NaN")}, {"stop_price": D(90), "side": "SELL"},
        {"stop_price": D(95), "order_type": "LIMIT", "limit_price": D(95)},
    ):  # fmt: skip
        with pytest.raises(engine.PaperError, match="salida"):
            trade(acc, aaa, 1, **kw)
    assert PaperOrder.objects.count() == 1  # un error de captura no deja rastro


def test_el_resumen_avisa_al_llegar_al_precio_de_salida_y_no_vende(user):
    aaa = make("AAA", 100)
    acc = account(user)
    trade(acc, aaa, 2, now=YESTERDAY, stop_price=D(80))
    trade(acc, aaa, 1, now=YESTERDAY + timedelta(minutes=1), stop_price=D(90))
    trade(acc, aaa, 1, now=YESTERDAY + timedelta(minutes=2))  # sin salida: sigue la anterior
    position = svc.summary(acc, NOW)["positions"][0]
    assert position["stop"] == 90 and position["below_stop"] is False
    record_price(aaa, D(90), "MANUAL", NOW)
    assert svc.summary(acc, NOW)["positions"][0]["below_stop"] is True
    assert svc.account_state(acc).quantity(aaa.id) == 4
    trade(acc, aaa, 4, "SELL")
    trade(acc, aaa, 1, now=NOW + timedelta(minutes=1))
    assert svc.summary(acc, NOW)["positions"][0]["stop"] is None  # la salida de lo ya vendido no se hereda


def test_el_horario_frena_solo_compras_nuevas(user):
    aaa = make("AAA", 100, NOW)  # NOW son las 12:00 en México
    acc = account(user, buy_from="08:30", buy_until="12:00")
    o = trade(acc, aaa, 1)
    assert o.status == "REJECTED" and "08:30 a 12:00" in o.reason
    early = NOW - timedelta(minutes=1)
    assert trade(acc, aaa, 1, now=early).status == "FILLED"
    waiting = trade(acc, aaa, 1, now=early, order_type="LIMIT", limit_price=D(90))
    assert trade(acc, aaa, 1, "SELL").status == "FILLED"
    assert trade(acc, aaa, 1, order_type="LIMIT", limit_price=D(90)).status == "REJECTED"
    record_price(aaa, D(85), "MANUAL", NOW)
    assert svc.process_pending(acc, NOW)["filled"] == [waiting.id]  # ya estaba puesta
    s = svc.limits_status(acc, NOW)
    assert (s["buy_from"], s["buy_until"]) == ("08:30", "12:00") and s["hours_blocked"]
    assert svc.limits_status(acc, early)["hours_blocked"] is None


def test_por_emisora_se_cambia_y_vacio_vuelve_al_de_fabrica(client, user):
    acc, aaa = account(user, max_position_pct="0.35"), make("AAA", 100, NOW)
    url = f"/api/v1/paper/accounts/{acc.id}/limits"
    body = {**NONE, "max_position_pct": "0.125", "buy_from": "08:30", "buy_until": "15:00"}
    r = client.put(url, body, format="json").json()
    assert (r["max_position_pct"], r["buy_from"]) == ("0.125000", "08:30")
    text = PaperJournalEntry.objects.get().text
    assert "por emisora 12.5 %" in text and "comprar desde 08:30, comprar hasta 15:00" in text
    acc.refresh_from_db()
    assert "12.5%" in trade(acc, aaa, 13, now=NOW - timedelta(hours=1)).reason
    r = client.put(url, NONE, format="json").json()
    assert r["max_position_pct"] == "0.350000" and r["buy_from"] is None


def test_la_api_recibe_y_devuelve_el_precio_de_salida(client, user):
    make("AAA", 100, datetime.now(UTC))
    acc = account(user)
    url = f"/api/v1/paper/accounts/{acc.id}/orders"
    body = {"ticker": "AAA", "side": "BUY", "quantity": "1", "stop_price": "80"}
    r = client.post(url, body, format="json")
    assert r.status_code == 201 and r.json()["stop_price"] == "80.000000"
    assert client.post(url, {**body, "stop_price": "x"}, format="json").status_code == 400
    assert client.post(url, {**body, "side": "SELL"}, format="json").status_code == 400
