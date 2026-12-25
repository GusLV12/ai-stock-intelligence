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
    free = svc.set_limits(acc, None, None)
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
    r = client.put(url, {"max_daily_loss_pct": "0.025", "max_open_positions": "5"}, format="json")
    assert r.status_code == 200
    assert (r.json()["max_daily_loss_pct"], r.json()["max_open_positions"]) == ("0.025000", 5)
    client.put(
        url, {"max_daily_loss_pct": "0.0250", "max_open_positions": 5}, format="json"
    )  # igual: no repite
    entry = PaperJournalEntry.objects.get(account=acc)
    assert "Ahora: pérdida diaria 2.5 %, posiciones abiertas 5." in entry.text
    acc.refresh_from_db()
    assert acc.config == {
        "slippage_bps": "0", "max_position_pct": "1", "max_daily_loss_pct": "0.025", "max_open_positions": "5",
    }  # fmt: skip
    r = client.put(url, {"max_daily_loss_pct": "", "max_open_positions": None}, format="json")
    assert r.json()["max_daily_loss_pct"] is None and PaperJournalEntry.objects.count() == 2
    limits = client.get(f"/api/v1/paper/accounts/{acc.id}").json()["limits"]
    assert limits["open_positions"] == 0 and limits["loss_blocked"] is None and not limits["positions_full"]


@pytest.mark.parametrize(
    "body",
    [
        {"max_daily_loss_pct": "0", "max_open_positions": None}, {"max_daily_loss_pct": "1.5", "max_open_positions": None},
        {"max_daily_loss_pct": "x", "max_open_positions": None}, {"max_daily_loss_pct": "NaN", "max_open_positions": None},
        {"max_daily_loss_pct": None, "max_open_positions": "2.5"}, {"max_daily_loss_pct": None, "max_open_positions": 0},
        {"max_daily_loss_pct": None, "max_open_positions": 101}, {"max_open_positions": 3}, {}, [],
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
    assert (
        client.put(url, {"max_daily_loss_pct": None, "max_open_positions": 1}, format="json").status_code
        == 404
    )
