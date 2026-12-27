from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model

from modules.instruments.models import Instrument
from modules.pricing.services import record_price
from modules.technical.models import TechnicalClose

from . import services as svc
from .engine import Fill, PaperError, Split, replay
from .models import PaperOrder

T0 = datetime(2026, 11, 10, 18, 0, tzinfo=UTC)
SPLIT = date(2026, 11, 12)


@pytest.fixture
def ctx(db):
    user = get_user_model().objects.create_user("ana")
    ins = Instrument.objects.create(asset_class="STOCK", name="AAA", quantity_scale=2)
    acc = svc.create_account(user, "Práctica", D(10_000), {"slippage_bps": "0", "max_position_pct": "0.9"})
    type(acc).objects.filter(pk=acc.pk).update(created_at=T0)
    acc.refresh_from_db()
    record_price(ins, D(100), "MANUAL", T0 - timedelta(hours=1))
    return acc, ins


def closes(ins, ratio=D(2)):
    """Cierres como quedan tras un split el 12 y una descarga posterior: el cierre viejo no cambia, el ajustado sí."""
    for i in range(8):
        day = date(2026, 11, 7) + timedelta(i)
        new = D(100) / ratio
        TechnicalClose.objects.create(
            instrument=ins, date=day, close=D(100) if day < SPLIT else new, adj_close=new, currency="USD", provider="P"
        )  # fmt: skip


def order(acc, ins, side, qty, when, **kw):
    o = svc.place_order(acc, ins, side, D(qty), now=when, **kw)
    PaperOrder.objects.filter(pk=o.pk).update(created_at=when)
    return PaperOrder.objects.get(pk=o.pk)


@pytest.mark.parametrize(
    ("ratio", "shares", "cost"), [(D(2), 20, 50), (D("0.1"), 1, 1000), (D("1.5"), 15, 0)]
)
def test_un_split_no_cambia_el_valor_ni_la_curva(ctx, ratio, shares, cost):
    acc, ins = ctx
    bought = order(acc, ins, "BUY", 10, T0)
    closes(ins, ratio)
    s = svc.summary(acc, T0 + timedelta(days=4))
    pos = s["positions"][0]
    assert pos["quantity"] == shares
    assert abs(s["equity"] - 10_000) < D("0.001")
    assert not cost or pos["avg_cost"] == cost
    assert all(abs(p["equity"] - 10_000) < D("0.001") for p in svc.equity_curve(acc))
    bought.refresh_from_db()
    assert (bought.quantity, bought.fill_price) == (10, 100)  # la orden guardada no se modifica


def test_se_puede_vender_todo_despues_del_split(ctx):
    acc, ins = ctx
    order(acc, ins, "BUY", 10, T0)
    closes(ins)
    record_price(ins, D(55), "MANUAL", T0 + timedelta(days=5))
    assert order(acc, ins, "SELL", 20, T0 + timedelta(days=5, minutes=1)).status == "FILLED"
    s = svc.summary(acc, T0 + timedelta(days=6))
    assert (s["realized"], s["cash"], s["positions"]) == (100, 10_100, [])
    assert svc.equity_curve(acc)[-1]["equity"] == 10_100


def test_orden_limitada_pendiente_se_convierte_y_deja_constancia(ctx):
    acc, ins = ctx
    o = order(acc, ins, "BUY", 10, T0, order_type="LIMIT", limit_price=D(90))
    closes(ins)
    now = T0 + timedelta(days=5)
    svc.process_pending(acc, now)
    o.refresh_from_db()
    assert o.status == "PENDING"  # 50 equivale a 100: el límite de 90 es ahora 45
    record_price(ins, D(44), "MANUAL", now)
    svc.process_pending(acc, now + timedelta(minutes=1))
    o.refresh_from_db()
    assert (o.status, o.quantity, o.limit_price) == ("FILLED", 20, 45)
    assert "10 títulos a 90" in o.reason


def test_un_salto_sin_confirmar_no_se_ejecuta(ctx):
    acc, ins = ctx
    TechnicalClose.objects.create(
        instrument=ins, date=T0.date(), close=100, adj_close=100, currency="USD", provider="P"
    )
    pending = order(acc, ins, "BUY", 5, T0, order_type="LIMIT", limit_price=D(90))
    record_price(ins, D(50), "MANUAL", T0 + timedelta(days=2))
    now = T0 + timedelta(days=2, minutes=1)
    new = order(acc, ins, "BUY", 1, now)
    assert new.status == "REJECTED" and "split" in new.reason
    svc.process_pending(acc, now)
    pending.refresh_from_db()
    assert pending.status == "PENDING"


def test_orden_decidida_con_precio_anterior_se_aplica_antes_del_split():
    at = datetime(2026, 11, 12, 15, tzinfo=UTC)
    split = [Split(1, SPLIT, D(2))]
    old = Fill(1, 1, "BUY", D(10), D(100), D(0), at, SPLIT - timedelta(1))
    new = Fill(1, 1, "BUY", D(10), D(50), D(0), at, SPLIT)
    assert replay(D(1000), [old], split).quantity(1) == 20
    assert replay(D(1000), [new], split).quantity(1) == 10
    with pytest.raises(PaperError):
        replay(D(1000), [new, Fill(2, 1, "SELL", D(11), D(50), D(0), at, SPLIT)], split)


def test_el_precio_de_salida_sigue_al_split(ctx):
    acc, ins = ctx
    svc.set_limits(acc, {"max_trade_loss_pct": D("0.05")})
    acc.refresh_from_db()
    order(acc, ins, "BUY", 10, T0, stop_price=D(80))
    waiting = order(acc, ins, "BUY", 10, T0, order_type="LIMIT", limit_price=D(90), stop_price=D(70))
    closes(ins)
    later = T0 + timedelta(days=5)  # después del último cierre guardado
    record_price(ins, D(44), "MANUAL", later)
    assert svc.summary(acc, later)["positions"][0]["stop"] == 40
    assert svc.process_pending(acc, later)["filled"] == [waiting.id]
    waiting.refresh_from_db()
    assert (waiting.quantity, waiting.limit_price, waiting.stop_price) == (20, 45, 35)
    assert svc.summary(acc, later)["positions"][0]["stop"] == 35  # la de la compra más reciente
