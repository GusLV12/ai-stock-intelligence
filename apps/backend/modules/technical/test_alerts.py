from datetime import UTC, datetime, timedelta
from decimal import Decimal as D
from io import StringIO

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.utils import timezone
from rest_framework.test import APIClient

from modules.instruments.models import Instrument, InstrumentIdentifier
from modules.pricing.history_models import DailyClose
from modules.pricing.providers import Quote
from modules.pricing.services import record_price
from modules.technical.management.commands import evaluate_alerts as command

from .models import PriceAlert


@pytest.fixture
def ctx(db):
    user = get_user_model().objects.create_user("ana", password="x")
    ins = Instrument.objects.create(asset_class="STOCK", name="AAA", quantity_scale=8)
    InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value="AAA")
    c = APIClient()
    c.force_authenticate(user)
    return c, user, ins


def post(c, body):
    return c.post("/api/v1/technical/alerts", body, format="json")


def test_alerta_de_precio_se_dispara_una_sola_vez_con_el_detalle(ctx):
    c, _, ins = ctx
    record_price(ins, D(90), "MANUAL", datetime.now(UTC) - timedelta(hours=3))
    a = post(c, {"ticker": "aaa", "kind": "PRICE_ABOVE", "threshold": "100", "note": "romper 100"}).json()
    assert a["active"] is True and a["threshold"] == "100.000000" and a["currency"] == ins.currency
    assert c.post("/api/v1/technical/alerts/evaluate").json()["triggered"] == []  # 90 < 100: aún no
    record_price(ins, D(101), "YAHOO_UNOFFICIAL", datetime.now(UTC) - timedelta(hours=2))
    r = c.post("/api/v1/technical/alerts/evaluate").json()
    d = r["triggered"][0]
    assert d["id"] == a["id"] and d["active"] is False and d["triggered_at"]
    assert d["triggered_detail"]["price"] == "101" and d["triggered_detail"]["provider"] == "YAHOO_UNOFFICIAL"
    assert d["triggered_detail"]["age_hours"] == 2.0 and d["triggered_detail"]["stale"] is False
    assert "no se envía ninguna notificación" in r["note"]
    assert c.post("/api/v1/technical/alerts/evaluate").json()["triggered"] == []  # idempotente


def test_precio_bajo_y_dato_viejo_se_marca_como_stale(ctx):
    c, _, ins = ctx
    record_price(ins, D(50), "MANUAL", datetime.now(UTC) - timedelta(days=10))
    post(c, {"ticker": "AAA", "kind": "PRICE_BELOW", "threshold": "60"})
    d = c.post("/api/v1/technical/alerts/evaluate").json()["triggered"][0]["triggered_detail"]
    assert d["stale"] is True and d["age_hours"] > 72  # se dispara, pero declara que el precio es viejo


def test_alerta_de_senal_usa_las_velas_guardadas_y_su_regla(ctx):
    c, _, ins = ctx
    today = timezone.localdate()  # el día de México, como la app
    rows = [
        DailyClose(
            instrument=ins,
            date=today - timedelta(days=30 - i),
            close=D(100),
            currency="USD",
            provider="YAHOO_UNOFFICIAL",
        )
        for i in range(29)
    ]
    rows.append(
        DailyClose(instrument=ins, date=today, close=D(108), currency="USD", provider="YAHOO_UNOFFICIAL")
    )
    DailyClose.objects.bulk_create(rows)
    post(c, {"ticker": "AAA", "kind": "SIGNAL", "signal_id": "breakout"})
    post(c, {"ticker": "AAA", "kind": "SIGNAL", "signal_id": "oversold"})
    fired = c.post("/api/v1/technical/alerts/evaluate").json()["triggered"]
    assert [f["signal_id"] for f in fired] == ["breakout"]
    assert "máximo de los 20" in fired[0]["triggered_detail"]["rule"] and fired[0]["triggered_detail"][
        "as_of"
    ] == str(today)
    pendiente = [a for a in c.get("/api/v1/technical/alerts").json() if a["active"]]
    assert [a["signal_id"] for a in pendiente] == ["oversold"]


def test_sin_datos_no_se_dispara_ni_falla(ctx):
    c, _, _ = ctx
    post(c, {"ticker": "AAA", "kind": "PRICE_ABOVE", "threshold": "1"})
    post(c, {"ticker": "AAA", "kind": "SIGNAL", "signal_id": "breakout"})
    r = c.post("/api/v1/technical/alerts/evaluate").json()
    assert r["triggered"] == [] and r["evaluated"] == 2


def test_cancelar_una_alerta(ctx):
    c, _, ins = ctx
    record_price(ins, D(200), "MANUAL", datetime.now(UTC))
    a = post(c, {"ticker": "AAA", "kind": "PRICE_ABOVE", "threshold": "100"}).json()
    assert c.post(f"/api/v1/technical/alerts/{a['id']}/cancel").json()["active"] is False
    assert c.post("/api/v1/technical/alerts/evaluate").json()["triggered"] == []  # cancelada: no se dispara


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"ticker": "ZZZ", "kind": "PRICE_ABOVE", "threshold": 1},
        {"ticker": "AAA", "kind": "otro"},
        {"ticker": "AAA", "kind": "PRICE_ABOVE"},
        {"ticker": "AAA", "kind": "PRICE_ABOVE", "threshold": "abc"},
        {"ticker": "AAA", "kind": "PRICE_ABOVE", "threshold": 0},
        {"ticker": "AAA", "kind": "PRICE_BELOW", "threshold": "NaN"},
        {"ticker": "AAA", "kind": "SIGNAL"},
        {"ticker": "AAA", "kind": "SIGNAL", "signal_id": "inventada"},
    ],
)
def test_validaciones(ctx, body):
    assert post(ctx[0], body).status_code == 400


def test_limite_de_alertas_activas(ctx):
    c, user, ins = ctx
    PriceAlert.objects.bulk_create(
        [PriceAlert(user=user, instrument=ins, kind="PRICE_ABOVE", threshold=D(1)) for _ in range(100)]
    )
    assert post(c, {"ticker": "AAA", "kind": "PRICE_ABOVE", "threshold": 1}).status_code == 400


def test_aislamiento_y_autenticacion(ctx):
    c, _, ins = ctx
    record_price(ins, D(200), "MANUAL", datetime.now(UTC))
    a = post(c, {"ticker": "AAA", "kind": "PRICE_ABOVE", "threshold": "100"}).json()
    otro = APIClient()
    otro.force_authenticate(get_user_model().objects.create_user("beto", password="x"))
    assert otro.get("/api/v1/technical/alerts").json() == []
    assert otro.post(f"/api/v1/technical/alerts/{a['id']}/cancel").status_code == 404
    assert (
        otro.post("/api/v1/technical/alerts/evaluate").json()["triggered"] == []
    )  # no evalúa alertas ajenas
    assert PriceAlert.objects.get(pk=a["id"]).active is True
    assert APIClient().get("/api/v1/technical/alerts").status_code in (401, 403)


def test_comando_evalua_todas_las_alertas(ctx):
    c, _, ins = ctx
    record_price(ins, D(200), "MANUAL", datetime.now(UTC))
    post(c, {"ticker": "AAA", "kind": "PRICE_ABOVE", "threshold": "100"})
    out = StringIO()
    call_command("evaluate_alerts", stdout=out)
    assert "evaluadas: 1" in out.getvalue() and "disparadas: 1" in out.getvalue()
    out = StringIO()
    call_command("evaluate_alerts", stdout=out)
    assert "evaluadas: 0" in out.getvalue()


def test_comando_de_avisos_pide_solo_los_precios_de_las_alertas_y_no_repite(ctx, monkeypatch):
    c = ctx[0]
    asked = []

    class Fake:
        name = "FAKE"

        def fetch_quote(self, symbol):
            asked.append(symbol)
            return Quote(symbol, D(120), "USD", datetime.now(UTC), True)

    monkeypatch.setattr(command, "_providers", lambda: [Fake()])
    post(c, {"ticker": "AAA", "kind": "PRICE_ABOVE", "threshold": "100", "note": "vender\tparte"})
    out = StringIO()
    call_command("evaluate_alerts", "--actualizar", "--avisos", stdout=out)
    title, text = out.getvalue().strip().split("\t")
    assert (
        asked == ["AAA"]
        and title == "AAA en 120"
        and "sobre tu alerta de 100" in text
        and text.endswith("Nota: vender parte")
    )
    again = StringIO()
    call_command("evaluate_alerts", "--actualizar", "--avisos", stdout=again)
    assert again.getvalue() == "" and asked == ["AAA"]  # sin alertas activas no se consulta a nadie


def test_al_crearla_se_ponen_al_dia_los_cierres_y_dice_si_ya_se_cumple(ctx, monkeypatch):
    c, _, ins = ctx
    record_price(ins, D(100), "MANUAL", datetime.now(UTC) - timedelta(days=6))
    asked = []

    def catch_up(instrument):
        asked.append(instrument)
        record_price(instrument, D(80), "YAHOO_UNOFFICIAL", datetime.now(UTC) - timedelta(hours=1))

    monkeypatch.setattr("modules.technical.alerts_api.catch_up", catch_up)
    # Con el precio viejo (100) faltaba bajar; con el nuevo ya bajó.
    low = post(c, {"ticker": "AAA", "kind": "PRICE_BELOW", "threshold": "90"}).json()
    high = post(c, {"ticker": "AAA", "kind": "PRICE_ABOVE", "threshold": "90"}).json()
    assert (low["met"], high["met"]) == (True, False) and asked == [ins, ins]
    assert low["active"] and low["instrument_id"] == ins.id  # se marca cumplida al evaluarla, no al crearla
    assert post(c, {"ticker": "AAA", "kind": "PRICE_BELOW", "threshold": "-1"}).status_code == 400
    assert len(asked) == 2  # lo que se rechaza no descarga nada


def test_la_ficha_solo_trae_las_alertas_activas_de_esa_emisora_y_ese_usuario(ctx):
    c, user, ins = ctx
    other = Instrument.objects.create(asset_class="STOCK", name="BBB")
    stranger = get_user_model().objects.create_user("eva", password="x")
    mine = PriceAlert.objects.create(user=user, instrument=ins, kind="PRICE_BELOW", threshold=D(90))
    for owner, instrument, active in ((user, other, True), (user, ins, False), (stranger, ins, True)):
        PriceAlert.objects.create(
            user=owner, instrument=instrument, kind="PRICE_BELOW", threshold=D(1), active=active
        )
    data = c.get("/api/v1/research/sheet", {"ticker": "AAA"}).json()
    assert [a["id"] for a in data["alerts"]] == [mine.id]
