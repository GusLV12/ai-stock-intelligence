from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from modules.accounts.models import InvestmentAccount
from modules.instruments.models import Instrument, InstrumentIdentifier
from modules.portfolio.services import record_buy
from modules.pricing.history_models import DailyClose
from modules.technical.models import PriceAlert, WatchlistEntry

from .watchlist import MAX_ENTRIES, moves, watched

URL = "/api/v1/portfolio/watchlist"
TODAY = date(2026, 6, 10)  # miércoles


def stock(ticker, closes=(), last=TODAY, **extra):
    ins = Instrument.objects.create(asset_class="STOCK", name=f"Ficticia {ticker}", currency="USD", **extra)
    InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value=ticker)
    DailyClose.objects.bulk_create(
        DailyClose(
            instrument=ins,
            date=last - timedelta(days=n),
            close=D(c),
            currency="USD",
            provider="YAHOO_UNOFFICIAL",
        )
        for n, c in enumerate(reversed(closes))
    )
    return ins


@pytest.fixture
def user(db):
    return get_user_model().objects.create_user("ana", password="x")


@pytest.fixture
def client(user):
    api = APIClient()
    api.force_authenticate(user)
    return api


def follow(user, ins, day):
    entry = WatchlistEntry.objects.create(user=user, instrument=ins)
    WatchlistEntry.objects.filter(pk=entry.pk).update(
        created_at=datetime(day.year, day.month, day.day, 16, tzinfo=UTC)
    )


def test_cierre_cambio_del_dia_rango_y_desde_que_la_sigues(user):
    ins = stock("AAA", [100] * 370 + [80] * 10 + [90] * 9 + [99])
    follow(user, ins, TODAY - timedelta(days=15))  # ese día cerró en 80
    (row,) = watched(user, TODAY)["rows"]
    assert (row["price"], row["date"], row["stale"]) == ("99.00", TODAY, False)
    assert (row["day_pct"], row["since_pct"]) == ("10.00", "23.75")
    assert (row["high"], row["low"], row["from_high_pct"], row["complete"]) == (
        "100.00",
        "80.00",
        "-1.00",
        True,
    )
    assert (row["held"], row["sheet"]) == (False, True)


def test_sin_datos_suficientes_lo_dice_y_no_inventa(user):
    follow(user, stock("NADA"), TODAY)
    follow(user, stock("CORTA", [10, 11]), TODAY)
    follow(user, stock("VIEJA", [10] * 40, last=TODAY - timedelta(days=30)), TODAY)
    rows = {r["ticker"]: r for r in watched(user, TODAY)["rows"]}
    assert rows["NADA"]["price"] is None and rows["NADA"]["reason"] == "no hay cierres guardados"
    assert rows["CORTA"]["day_pct"] == "10.00" and "faltan cierres" in rows["CORTA"]["reason"]
    assert rows["CORTA"]["since_pct"] is None  # se sigue desde hoy: todavía no hay otra sesión
    assert rows["VIEJA"]["stale"] is True and rows["VIEJA"]["since_pct"] is None


def test_no_mide_contra_un_cierre_muy_anterior():
    old, new = TODAY - timedelta(days=40), TODAY
    found = moves([(old, D(10)), (new, D(20))], TODAY - timedelta(days=20))
    assert found == {"day_pct": None, "since_pct": None}


def test_se_agrega_por_simbolo_y_se_ve_en_la_ficha(client, user):
    ins = stock("AAA", [10] * 30)
    assert client.get("/api/v1/research/sheet?ticker=AAA").json()["watched"] is False
    for _ in range(2):  # repetirla no la duplica
        reply = client.post(URL, {"ticker": " aaa "}, format="json")
        assert reply.status_code == 201 and [r["ticker"] for r in reply.json()["rows"]] == ["AAA"]
    assert client.get("/api/v1/research/sheet?ticker=AAA").json()["watched"] is True
    account = InvestmentAccount.objects.create(owner=user, name="GBM", broker="GBM_USA")
    record_buy(
        account=account,
        instrument=ins,
        quantity=D(1),
        price=D(10),
        executed_at=datetime(2026, 1, 5, 18, tzinfo=UTC),
    )
    assert client.get(URL).json()["rows"][0]["held"] is True
    other = APIClient()
    other.force_authenticate(get_user_model().objects.create_user("otra", password="x"))
    assert other.get(URL).json() == {"rows": []}


@pytest.mark.parametrize("ticker", [None, "", "X" * 21, "NOEXISTE", 5, ["AAA"]])
def test_simbolos_que_no_se_pueden_seguir(client, ticker):
    assert client.post(URL, {"ticker": ticker}, format="json").status_code == 400
    assert not WatchlistEntry.objects.exists()


def test_hay_un_maximo_de_emisoras(client, user):
    many = Instrument.objects.bulk_create(
        Instrument(asset_class="STOCK", name=str(n), currency="USD") for n in range(MAX_ENTRIES)
    )
    WatchlistEntry.objects.bulk_create(WatchlistEntry(user=user, instrument=i) for i in many)
    stock("AAA")
    assert "hasta 100" in client.post(URL, {"ticker": "AAA"}, format="json").json()["ticker"]


def test_exige_sesion(db):
    assert APIClient().get(URL).status_code in (401, 403)


def test_muestra_los_precios_en_que_avisa(user):
    ins = stock("AAA", [10, 11])
    follow(user, ins, TODAY)
    stranger = get_user_model().objects.create_user("eva", password="x")
    for owner, extra in (
        (user, {"kind": "PRICE_ABOVE", "threshold": D(15)}),
        (user, {"kind": "PRICE_BELOW", "threshold": D(8)}),
        (user, {"kind": "PRICE_BELOW", "threshold": D(5), "active": False}),
        (user, {"kind": "SIGNAL", "signal_id": "breakout"}),
        (stranger, {"kind": "PRICE_BELOW", "threshold": D(3)}),
    ):
        PriceAlert.objects.create(user=owner, instrument=ins, **extra)
    assert watched(user, TODAY)["rows"][0]["alerts"] == [D(8), D(15)]
