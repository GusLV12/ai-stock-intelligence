from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from modules.accounts.models import InvestmentAccount
from modules.instruments.models import Instrument, InstrumentIdentifier
from modules.portfolio.models import Transaction
from modules.portfolio.services import get_position, record_buy, record_cash_event
from modules.pricing.services import record_price

from .pending import pending_sales
from .services import ImportError_
from .snapshots import import_snapshot, reconcile
from .sync import apply_snapshot_sync, plan_snapshot_sync, reconcile_cash
from .test_snapshots import AS_OF, make_xlsx

D1 = AS_OF
D2 = AS_OF + timedelta(days=10)


def row(ticker, qty, avg, price="$100.00", cash=None):
    return [ticker, qty, avg, price, "-", "$1.00", "$0.00", "0%", "0%", "$1.00", "1%"]


@pytest.fixture
def account(db):
    user = get_user_model().objects.create_user("sync", password="x")
    return InvestmentAccount.objects.create(owner=user, name="GBM", broker="GBM_USA")


def instrument(ticker, price=None):
    ins = Instrument.objects.create(asset_class="STOCK", name=ticker, quantity_scale=8)
    InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value=ticker)
    if price is not None:
        record_price(ins, D(price), "GBM_REPORT", D1)
    return ins


def snap(account, rows, when, cash="$0.010"):
    return import_snapshot(account, make_xlsx(rows, cash=cash), as_of=when)


def test_libro_vacio_crea_emisoras_y_compras_estimadas(account):
    s = snap(account, [row("AAA", 2.5, "$100.00"), row("BBB", 4, "$20.50")], D1)
    plan = plan_snapshot_sync(s)
    assert plan["summary"] == {"buys": 2, "sells": 0, "new_instruments": 2, "blocked": 0}
    assert all(m["estimated"] for m in plan["moves"])
    assert not Transaction.objects.exists()  # el plan no escribe
    apply_snapshot_sync(s)
    ins = Instrument.objects.get(name="AAA")
    assert ins.quantity_scale == 8 and get_position(account, ins).quantity == D("2.5")
    tx = Transaction.objects.get(instrument=ins)
    assert tx.origin == "SNAPSHOT" and tx.executed_at == D1
    s.refresh_from_db()
    assert s.synced_at is not None
    assert {r["status"] for r in reconcile(s)} == {"ok"}


def test_compra_adicional_usa_el_costo_implicito(account):
    ins = instrument("AAA")
    record_buy(
        account=account, instrument=ins, quantity=D(2), price=D(100), executed_at=D1 - timedelta(days=5)
    )
    s = snap(account, [row("AAA", 3, "$110.00")], D2)  # costo total 330: lo nuevo costó 130 por título
    (move,) = plan_snapshot_sync(s)["moves"]
    assert move["action"] == "BUY" and D(move["quantity"]) == 1 and D(move["price"]) == D("130.0000")
    apply_snapshot_sync(s)
    pos = get_position(account, ins)
    assert pos.quantity == 3 and pos.average_cost == D(110)
    assert {r["status"] for r in reconcile(s)} == {"ok"}


def test_venta_parcial_usa_el_precio_del_reporte_y_fifo(account):
    ins = instrument("AAA")
    record_buy(
        account=account, instrument=ins, quantity=D(4), price=D(100), executed_at=D1 - timedelta(days=5)
    )
    s = snap(account, [row("AAA", 1.5, "$100.00", price="$120.00")], D2)
    (move,) = plan_snapshot_sync(s)["moves"]
    assert move["action"] == "SELL" and D(move["quantity"]) == D("2.5") and D(move["price"]) == 120
    apply_snapshot_sync(s)
    pos = get_position(account, ins)
    assert pos.quantity == D("1.5") and pos.realized_pnl == D(50)


def test_emisora_ausente_del_reporte_se_vende_completa_al_ultimo_precio(account):
    sony = instrument("SONY", price="25")
    record_buy(
        account=account, instrument=sony, quantity=D(8), price=D(20), executed_at=D1 - timedelta(days=5)
    )
    other = instrument("AAA")
    record_buy(
        account=account, instrument=other, quantity=D(1), price=D(10), executed_at=D1 - timedelta(days=5)
    )
    s = snap(account, [row("AAA", 1, "$10.00")], D2)
    (move,) = plan_snapshot_sync(s)["moves"]
    assert (move["ticker"], move["action"], D(move["quantity"]), D(move["price"])) == ("SONY", "SELL", 8, 25)
    assert "GBM_REPORT" in move["price_basis"]
    apply_snapshot_sync(s)
    assert get_position(account, sony).quantity == 0
    assert get_position(account, sony).realized_pnl == D(40)


def test_sin_precio_conocido_la_venta_no_genera_ganancia(account):
    sony = instrument("SONY")
    record_buy(
        account=account, instrument=sony, quantity=D(2), price=D(20), executed_at=D1 - timedelta(days=5)
    )
    other = instrument("AAA")
    record_buy(
        account=account, instrument=other, quantity=D(1), price=D(10), executed_at=D1 - timedelta(days=5)
    )
    s = snap(account, [row("AAA", 1, "$10.00")], D2)
    (move,) = plan_snapshot_sync(s)["moves"]
    assert D(move["price"]) == 20 and "sin ganancia" in move["price_basis"]


def test_diferencia_menor_a_la_tolerancia_no_genera_movimientos(account):
    ins = instrument("AAA")
    record_buy(
        account=account,
        instrument=ins,
        quantity=D("2.00000001"),
        price=D(100),
        executed_at=D1 - timedelta(days=5),
    )
    s = snap(account, [row("AAA", 2, "$100.00")], D2)
    assert plan_snapshot_sync(s)["moves"] == []


def test_no_se_sincroniza_dos_veces_el_mismo_reporte(account):
    s = snap(account, [row("AAA", 1, "$10.00")], D1)
    apply_snapshot_sync(s)
    with pytest.raises(ImportError_, match="ya se sincronizó"):
        apply_snapshot_sync(s)


def test_un_reporte_anterior_a_movimientos_del_libro_se_rechaza(account):
    ins = instrument("AAA")
    record_buy(account=account, instrument=ins, quantity=D(1), price=D(10), executed_at=D2)
    s = snap(account, [row("AAA", 2, "$10.00")], D1)
    with pytest.raises(ImportError_, match="posteriores"):
        plan_snapshot_sync(s)


def test_la_sincronizacion_es_atomica(account, monkeypatch):
    s = snap(account, [row("AAA", 1, "$10.00"), row("BBB", 1, "$10.00")], D1)
    import modules.imports.sync as sync_mod

    calls = {"n": 0}
    real = sync_mod.record_buy

    def flaky(**kwargs):
        calls["n"] += 1
        if calls["n"] == 2:
            raise sync_mod.LedgerError("fallo simulado")
        return real(**kwargs)

    monkeypatch.setattr(sync_mod, "record_buy", flaky)
    with pytest.raises(ImportError_, match="fallo simulado"):
        apply_snapshot_sync(s)
    s.refresh_from_db()
    assert s.synced_at is None and not Transaction.objects.exists()


def test_segundo_reporte_solo_aplica_lo_que_cambio(account):
    s1 = snap(account, [row("AAA", 2, "$100.00"), row("BBB", 1, "$50.00")], D1)
    apply_snapshot_sync(s1)
    s2 = snap(account, [row("AAA", 3, "$100.00"), row("BBB", 1, "$50.00")], D2)
    plan = plan_snapshot_sync(s2)
    assert [(m["ticker"], m["action"]) for m in plan["moves"]] == [("AAA", "BUY")]
    apply_snapshot_sync(s2)
    assert {r["status"] for r in reconcile(s2)} == {"ok"}


def test_venta_pendiente_queda_estimada_al_aplicar_el_reporte(account):
    s1 = snap(account, [row("AAA", 5, "$10.00")], D1)
    apply_snapshot_sync(s1)
    s2 = snap(account, [row("AAA", 2, "$10.00")], D2)
    assert [p["status"] for p in pending_sales(account)] == ["pendiente_revision"]
    apply_snapshot_sync(s2)
    assert [p["status"] for p in pending_sales(account)] == ["estimada"]


def test_efectivo_no_comparable_con_movimientos_estimados(account):
    s = snap(account, [row("AAA", 1, "$10.00")], D1)
    apply_snapshot_sync(s)
    assert reconcile_cash(s)["status"] == "no_comparable"


def test_efectivo_comparable_con_libro_completo(account):
    ins = instrument("AAA")
    record_cash_event(account=account, kind="DEPOSIT", amount=D(110), occurred_at=D1 - timedelta(days=9))
    record_buy(
        account=account, instrument=ins, quantity=D(1), price=D(100), executed_at=D1 - timedelta(days=8)
    )
    ok = snap(account, [row("AAA", 1, "$100.00")], D1, cash="$10.00")
    assert reconcile_cash(ok)["status"] == "ok"
    mal = snap(account, [row("AAA", 1, "$100.00", price="$101.00")], D2, cash="$55.00")
    res = reconcile_cash(mal)
    assert res["status"] == "diferencia" and res["ledger"].startswith("10")


def _client(user):
    client = APIClient()
    client.force_authenticate(user)
    return client


def test_api_plan_y_aplicacion(account):
    s = snap(account, [row("AAA", 2, "$10.00")], D1)
    client = _client(account.owner)
    url = f"/api/v1/snapshots/{s.id}/sync"
    data = client.get(f"/api/v1/imports/positions?account={account.id}").json()
    (move,) = data["moves"]
    assert (data["snapshot"], data["matches"], move["action"], move["ticker"]) == (s.id, False, "BUY", "AAA")
    assert client.get(f"{url}-plan").json()["plan"]["token"] == data["token"]
    assert not Transaction.objects.exists()  # consultar no escribe

    for body in ({}, {"token": "otro"}):  # sin haber revisado ese plan no se aplica
        assert client.post(url, body, format="json").status_code == 400
    assert not Transaction.objects.exists()

    done = client.post(url, {"token": data["token"]}, format="json")
    assert done.status_code == 200 and done.json() == {"created": 1, "backup": None}
    assert Transaction.objects.get().origin == "SNAPSHOT"
    again = client.get(f"/api/v1/imports/positions?account={account.id}").json()
    assert again["matches"] and again["moves"] == []
    assert client.post(url, {"token": data["token"]}, format="json").status_code == 400
    assert Transaction.objects.count() == 1


def test_api_solo_se_aplica_el_reporte_mas_reciente(account):
    old = snap(account, [row("AAA", 2, "$10.00")], D1)
    snap(account, [row("AAA", 3, "$10.00")], D2)
    client = _client(account.owner)
    plan = client.get(f"/api/v1/snapshots/{old.id}/sync-plan").json()["plan"]
    assert "más reciente" in plan["reason"] and plan["moves"] == []
    assert client.post(f"/api/v1/snapshots/{old.id}/sync", {}, format="json").status_code == 400
    assert not Transaction.objects.exists()


def test_api_sin_respaldo_no_se_aplica(account, monkeypatch):
    from modules.imports import api

    def fail(label):
        raise OSError("disco lleno")

    monkeypatch.setattr(api, "backup_database", fail)
    s = snap(account, [row("AAA", 2, "$10.00")], D1)
    client = _client(account.owner)
    token = client.get(f"/api/v1/snapshots/{s.id}/sync-plan").json()["plan"]["token"]
    res = client.post(f"/api/v1/snapshots/{s.id}/sync", {"token": token}, format="json")
    assert res.status_code == 400 and "respaldar" in res.json()["detail"]
    assert not Transaction.objects.exists()


def test_api_de_otro_usuario_o_sin_sesion(account):
    s = snap(account, [row("AAA", 2, "$10.00")], D1)
    otro = _client(get_user_model().objects.create_user("otro", password="x"))
    assert otro.get(f"/api/v1/snapshots/{s.id}/sync-plan").status_code == 404
    assert otro.post(f"/api/v1/snapshots/{s.id}/sync").status_code == 404
    assert otro.get(f"/api/v1/imports/positions?account={account.id}").status_code == 400
    assert APIClient().get(f"/api/v1/snapshots/{s.id}/sync-plan").status_code in (401, 403)


def test_comparacion_expone_diferencia_de_costo_con_cantidad_igual(account):
    ins = instrument("AAA")
    record_buy(account=account, instrument=ins, quantity=D(2), price=D(10), executed_at=D1)
    s = snap(account, [row("AAA", 2, "$20.00")], D2)
    client = APIClient()
    client.force_authenticate(account.owner)
    result = client.get(f"/api/v1/snapshots/{s.id}/sync-plan")
    assert result.status_code == 200
    assert result.json()["reconciliation"][0]["status"] == "diferencia"
    assert D(result.json()["reconciliation"][0]["quantity_diff"]) == 0
    assert client.post(f"/api/v1/snapshots/{s.id}/sync").status_code == 400
    assert Transaction.objects.count() == 1


def test_el_historial_de_ventas_de_una_venta_inferida_queda_marcado(account):
    ins = instrument("AAA")
    record_buy(
        account=account, instrument=ins, quantity=D(2), price=D(10), executed_at=D1 - timedelta(days=3)
    )
    s = snap(account, [row("AAA", 1, "$10.00", price="$12.00")], D2)
    apply_snapshot_sync(s)
    sale = Transaction.objects.get(operation="SELL")
    assert sale.origin == "SNAPSHOT" and sale.broker_reference == f"SNAPSHOT-{s.id}-AAA"
    assert datetime.now(UTC) > sale.created_at - timedelta(minutes=1)


def test_los_precios_del_reporte_se_guardan_al_sincronizar_emisoras_nuevas(account):
    from modules.pricing.services import latest_price

    s1 = snap(account, [row("AAA", 2, "$10.00", price="$12.50"), row("BBB", 1, "$5.00", price="$6.00")], D1)
    apply_snapshot_sync(s1)
    assert latest_price(Instrument.objects.get(name="AAA")).price == D("12.50")
    # BBB desaparece del siguiente reporte: se vende al último precio conocido, no al costo.
    s2 = snap(account, [row("AAA", 2, "$10.00", price="$13.00")], D2)
    (move,) = plan_snapshot_sync(s2)["moves"]
    assert (move["ticker"], D(move["price"])) == ("BBB", D("6.00")) and "GBM_REPORT" in move["price_basis"]


def test_vende_una_emisora_cuyo_nombre_no_es_su_simbolo(account):
    ins = Instrument.objects.create(asset_class="STOCK", name="Ficticia, Inc.", quantity_scale=8)
    InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value="FCT")
    record_buy(
        account=account, instrument=ins, quantity=D(2), price=D(10), executed_at=D1 - timedelta(days=5)
    )
    s = snap(account, [row("AAA", 1, "$5.00")], D1)
    assert {r["ticker"] for r in reconcile(s)} == {"AAA", "FCT"}
    assert [m["ticker"] for m in plan_snapshot_sync(s)["moves"]] == ["FCT", "AAA"]
    apply_snapshot_sync(s)
    assert get_position(account, ins).quantity == 0
    assert Instrument.objects.count() == 2  # no se crea otra emisora con el nombre como símbolo


def test_un_split_inverso_no_se_registra_como_venta(account):
    ins = instrument("AAA")
    record_buy(
        account=account, instrument=ins, quantity=D(20), price=D(10), executed_at=D1 - timedelta(days=5)
    )
    (move,) = plan_snapshot_sync(snap(account, [row("AAA", 2, "$100.00")], D1))["moves"]
    assert move["action"] == "SELL" and "split inverso" in move["blocked"]
    # una venta de verdad conserva el costo por título, así que el costo total baja
    (move,) = plan_snapshot_sync(snap(account, [row("AAA", 2, "$10.00")], D2))["moves"]
    assert move["blocked"] is None
