from datetime import date, datetime, timedelta
from decimal import Decimal as D

import pytest
from django.db import models
from django.utils import timezone
from rest_framework.test import APIClient

from modules.accounts.models import InvestmentAccount
from modules.portfolio.services import record_buy
from modules.pricing.history_models import DailyClose
from modules.pricing.services import record_price
from modules.valuations.models import Valuation

from .attention import attention
from .decision_models import DecisionNote
from .models import PortfolioPolicy
from .test_sheet import client_for, instrument

URL = "/api/v1/research/decisions"


def sheet(client, ticker="AAA"):
    return client.get(f"/api/v1/research/sheet?ticker={ticker}").json()["decision"]


def closes(ins, prices, adj=None, last=None):
    last = last or timezone.localdate()
    for i, price in enumerate(reversed(prices)):
        DailyClose.objects.create(
            instrument=ins, date=last - timedelta(days=i), close=D(str(price)), currency="USD",
            adj_close=D(str(adj[-1 - i] if adj else price)), provider="YAHOO_UNOFFICIAL",
        )  # fmt: skip


def valuation(user, ins, **output):
    return Valuation.objects.create(user=user, instrument=ins, model_version="v", inputs={}, output=output)


def test_sin_datos_no_inventa_nada(db):
    instrument("AAA")
    _, client = client_for("ana")
    assert sheet(client) == {"value": None, "trend": None, "place": None, "notes": []}


def test_el_valor_estimado_se_compara_con_el_precio_de_hoy(db):
    ins = instrument("AAA")
    user, client = client_for("ana")
    record_price(ins, D(90), "MANUAL", timezone.now())
    valuation(user, ins, central_value="120", currency="USD", valuation_range={"low": "92", "high": "145"})
    value = sheet(client)["value"]
    assert [D(value[k]) for k in ("low", "central", "high", "margin")] == [92, 120, 145, D("0.25")]
    assert D(value["upside"]) == D("0.333333")
    # La más reciente manda, aunque no haya dado un valor.
    valuation(user, ins, central_value=None, valuation_range=None)
    assert sheet(client)["value"]["central"] is None


def test_un_split_posterior_ajusta_el_valor_y_la_conclusion(db):
    ins = instrument("AAA")
    user, client = client_for("ana")
    today = timezone.localdate()
    v = valuation(
        user, ins, central_value="120", currency="USD", valuation_range={"low": "100", "high": "140"}
    )
    note = DecisionNote.objects.create(user=user, instrument=ins, conclusion="WATCH", note="n", price=D(100))
    old = timezone.now() - timedelta(days=5)
    for model, pk in ((Valuation, v.pk), (DecisionNote, note.pk)):
        model.objects.filter(pk=pk).update(created_at=old)
    # 2 por 1 hace dos días: el cierre baja a la mitad y el ajustado no salta.
    closes(ins, [100, 100, 100, 100, 50, 50, 55], [50, 50, 50, 50, 50, 50, 55], today)
    found = sheet(client)
    assert (D(found["value"]["central"]), D(found["value"]["low"])) == (60, 50)
    assert D(found["notes"][0]["change"]) == D("0.1")


def test_la_tendencia_usa_la_media_de_200_sesiones(db):
    ins = instrument("AAA")
    _, client = client_for("ana")
    closes(ins, [100] * 199)
    short = sheet(client)["trend"]
    assert (short["average"], short["from_average"], short["sessions"], short["rsi"]) == (None, None, 199, 50)
    DailyClose.objects.all().delete()
    closes(ins, [100] * 199 + [120])
    full = sheet(client)["trend"]
    assert full["average"] == pytest.approx(100.1) and full["from_average"] == pytest.approx(120 / 100.1 - 1)
    assert full["date"] == timezone.localdate().isoformat() and full["stale"] is False


def test_el_lugar_en_la_cartera_y_solo_sus_limites(db):
    user, client = client_for("ana")
    account = InvestmentAccount.objects.create(owner=user, name="GBM", broker="GBM_USA")
    now = timezone.now()
    for ticker, quantity in (("NVDA", 6), ("AMD", 3), ("KO", 1)):
        ins = instrument(ticker)
        record_price(ins, D(100), "MANUAL", now)
        record_buy(account=account, instrument=ins, quantity=D(quantity), price=D(100), executed_at=now)
    instrument("INTC")
    place = sheet(client, "NVDA")["place"]
    assert (D(place["weight"]), D(place["sector_weight"]), place["has_policy"]) == (D("0.6"), D("0.9"), False)
    PortfolioPolicy.objects.create(user=user, name="P", max_position_pct=D(20), max_industry_pct=D(50))
    place = sheet(client, "NVDA")["place"]
    assert [(b["type"], D(b["weight_pct"])) for b in place["breaches"]] == [
        ("position", 60),
        ("industry", 90),
    ]
    assert sheet(client, "KO")["place"]["breaches"] == []  # los de otras emisoras no son suyos
    other = sheet(client, "INTC")["place"]  # no la tiene, pero su sector ya pesa
    assert (D(other["weight"]), other["sector"], D(other["sector_weight"])) == (0, place["sector"], D("0.9"))


def test_guardar_una_conclusion_con_su_precio(db):
    ins = instrument("AAA")
    record_price(ins, D(50), "MANUAL", timezone.now())
    _, client = client_for("ana")
    body = {"instrument": ins.id, "conclusion": "WATCH", "note": " Espero resultados ", "review_months": "3"}
    made = client.post(URL, body, format="json")
    assert made.status_code == 201, made.json()
    data = made.json()
    assert (data["note"], D(data["price"]), data["currency"]) == ("Espero resultados", 50, "USD")
    days = (date.fromisoformat(data["review_on"]) - timezone.localdate()).days
    assert 88 <= days <= 92
    again = client.post(URL, body, format="json")
    assert again.status_code == 400 and DecisionNote.objects.count() == 1
    assert client.post(URL, {**body, "review_months": ""}, format="json").json()["review_on"] is None
    record_price(ins, D(60), "MANUAL", timezone.now())
    assert [D(n["change"]) for n in sheet(client)["notes"]] == [D("0.2")] * 2
    _, stranger = client_for("otro")
    assert sheet(stranger)["notes"] == []


def test_la_conclusion_no_se_borra(db):
    user, _ = client_for("ana")
    note = DecisionNote.objects.create(user=user, instrument=instrument("AAA"), conclusion="WATCH", note="n")
    with pytest.raises(models.ProtectedError):
        note.delete()


@pytest.mark.parametrize(
    "change",
    [{"conclusion": "BUY"}, {"conclusion": None}, {"conclusion": ["WATCH"]}, {"note": "  "}, {"note": "x" * 1001},
     {"review_months": 2}, {"review_months": True}, {"review_months": [3]}, {"instrument": "x"}],
)  # fmt: skip
def test_rechaza_datos_invalidos(db, change):
    ins = instrument("AAA")
    _, client = client_for("ana")
    body = {"instrument": ins.id, "conclusion": "WATCH", "note": "n", "review_months": 3} | change
    assert client.post(URL, body, format="json").status_code == 400
    assert not DecisionNote.objects.exists()


def test_emisora_oculta_inexistente_o_sin_sesion(db):
    hidden = instrument("OCULTA", research_only=True)
    _, client = client_for("ana")
    for pk in (hidden.id, 999, None):
        body = {"instrument": pk, "conclusion": "WATCH", "note": "n"}
        assert client.post(URL, body, format="json").status_code == 404
    assert client.post(URL, [1], format="json").status_code == 400
    assert APIClient().post(URL, {}, format="json").status_code in (401, 403)


def test_avisa_en_la_fecha_y_solo_por_la_ultima_conclusion(db):
    user, _ = client_for("ana")
    ins, other = instrument("AAA"), instrument("BBB")
    now = datetime(2026, 6, 10, 18, tzinfo=timezone.get_current_timezone())

    def note(target, day, when, text="n"):
        made = DecisionNote.objects.create(
            user=user, instrument=target, conclusion="WATCH", note=text, review_on=day
        )
        DecisionNote.objects.filter(pk=made.pk).update(created_at=when)

    def found():
        return [
            (i["ticker"], i["note"]) for i in attention(user, now)["items"] if i["kind"] == "decision_review"
        ]

    note(ins, date(2026, 6, 10), now - timedelta(days=90), "vence hoy")
    note(other, date(2026, 6, 11), now - timedelta(days=90), "vence mañana")
    assert found() == [("AAA", "vence hoy")]
    note(ins, None, now - timedelta(days=1), "ya la revisé")
    assert found() == []
    stranger, _ = client_for("otro")
    assert attention(stranger, now)["items"] == []
