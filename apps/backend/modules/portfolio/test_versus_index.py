"""«Yo contra el S&P 500»: por año, por compra, con el mismo riesgo y con una parte en el índice. Datos ficticios."""

import random
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from modules.accounts.models import InvestmentAccount
from modules.instruments.models import Instrument, InstrumentIdentifier
from modules.portfolio.models import CashEvent, Transaction
from modules.portfolio.services import record_buy, record_sell
from modules.pricing.history_models import DailyClose
from modules.pricing.services import record_price

from .market_adjusted import market_adjusted
from .versus_index import versus_index

URL = "/api/v1/portfolio/versus-index"
NOW = datetime(2026, 7, 1, 18, tzinfo=UTC)


@pytest.fixture
def acc(db, monkeypatch):
    for module in ("versus_index", "stock_benchmark"):
        monkeypatch.setattr(f"modules.portfolio.{module}.timezone.now", lambda: NOW)
    user = get_user_model().objects.create_user("ana", password="x")
    return InvestmentAccount.objects.create(owner=user, name="GBM", broker="GBM_USA")


def at(day: date):
    return datetime(day.year, day.month, day.day, 18, tzinfo=UTC)


def series(ticker, closes: dict):
    ins = Instrument.objects.create(asset_class="STOCK", name=ticker, quantity_scale=8, currency="USD")
    InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value=ticker)
    DailyClose.objects.bulk_create(
        DailyClose(instrument=ins, date=d, close=D(str(p)), adj_close=D(str(p)), currency="USD", provider="T")
        for d, p in closes.items()
    )
    return ins


def daily(start: date, price):
    """Un cierre por día natural hasta hoy: `price(número de día)`."""
    return {start + timedelta(days=i): price(i) for i in range((NOW.date() - start).days + 1)}


def test_cada_anio_empieza_con_lo_que_se_tenia(acc):
    days = [date(2025, 6, 2), date(2025, 12, 31), date(2026, 3, 2), date(2026, 7, 1)]
    a = series("AAA", dict(zip(days, (100, 120, 150, 130), strict=True)))
    series("VOO", dict(zip(days, (100, 110, 121, 132), strict=True)))
    record_buy(account=acc, instrument=a, quantity=D(10), price=D(100), executed_at=at(days[0]))
    record_sell(account=acc, instrument=a, quantity=D(4), price=D(150), executed_at=at(days[2]))
    CashEvent.objects.create(
        account=acc, instrument=a, kind="DIVIDEND", amount=D(5), currency="USD", occurred_at=at(days[2])
    )
    record_price(a, D(130), "MANUAL", NOW)
    found = versus_index(acc.owner)
    y2025, y2026 = found["years"]
    # 2025: 1,000 → 1,200; el fondo, +10 %.
    assert (y2025["own"], y2025["index"], y2025["versus"]) == ("200.00", "100.00", "100.00")
    # 2026: 4 títulos de 480 a 600, 6 de 720 a 780 y 5 de dividendo; el fondo, 480 × 10 % y 720 × 20 %.
    assert (y2026["own"], y2026["index"], y2026["versus"]) == ("185.00", "192.00", "-7.00")
    assert found["totals"]["total"] == "385.00"  # los años suman tu ganancia
    assert found["rows"][0] | {"ticker": "AAA", "held": True, "year": "-7.00"} == found["rows"][0]


def test_si_solo_se_tiene_el_fondo_no_hay_ventaja_y_los_anios_suman(acc):
    """Con operaciones al azar: contra sí mismo la ventaja es cero cada año."""
    rng, start = random.Random(11), date(2024, 11, 4)
    closes = daily(start, lambda i: round(100 + i * 0.05 + 8 * random.Random(i).random(), 2))
    voo = series("VOO", closes)
    held = D(0)
    for day in sorted(closes)[:-1:9]:
        price = D(str(closes[day]))
        if held > 1 and rng.random() < 0.4:
            n = D(rng.randint(1, int(held)))
            record_sell(account=acc, instrument=voo, quantity=n, price=price, executed_at=at(day))
            held -= n
        else:
            n = D(rng.randint(1, 5))
            record_buy(account=acc, instrument=voo, quantity=n, price=price, executed_at=at(day))
            held += n
    record_price(voo, D(str(closes[NOW.date()])), "MANUAL", NOW)
    found = versus_index(acc.owner)
    assert [y["year"] for y in found["years"]] == [2024, 2025, 2026]
    assert {abs(D(y["versus"])) for y in found["years"]} == {D("0.00")}
    assert abs(sum(D(y["own"]) for y in found["years"]) - D(found["totals"]["total"])) <= D("0.03")
    assert found["decisions"]["reason"]  # comprar el propio fondo no es una decisión contra él


def test_un_split_posterior_a_la_venta_no_cambia_el_anio(acc):
    days = [date(2025, 6, 2), date(2025, 12, 31), date(2026, 3, 2), date(2026, 7, 1)]
    a = series("AAA", dict(zip(days, (100, 120, 150, 160), strict=True)))  # cierres ya divididos 4:1
    series("VOO", dict.fromkeys(days, 100))
    record_buy(account=acc, instrument=a, quantity=D(1), price=D(400), executed_at=at(days[0]))
    record_sell(account=acc, instrument=a, quantity=D(1), price=D(600), executed_at=at(days[2]))
    assert [y["own"] for y in versus_index(acc.owner)["years"]] == ["80.00", "120.00"]


def test_cada_compra_contra_el_indice_y_su_tipo(acc):
    start = date(2026, 1, 5)
    a = series("AAA", daily(start, lambda i: 100 if i < 20 else 80 if i < 60 else 120))
    series("VOO", daily(start, lambda i: 100 if i < 25 else 110))
    for days, price in ((0, 100), (20, 80), (60, 120)):
        record_buy(
            account=acc, instrument=a, quantity=D(1), price=D(price), executed_at=at(start + timedelta(days))
        )
    record_buy(  # sin fecha real: no se juzga
        account=acc, instrument=a, quantity=D(1), price=D(120), executed_at=at(date(2026, 6, 1)), origin="SNAPSHOT"
    )  # fmt: skip
    record_price(a, D(120), "MANUAL", NOW)
    found = versus_index(acc.owner)["decisions"]
    rows = {r["date"]: r for r in found["rows"]}
    assert [r["kind"] for _, r in sorted(rows.items())] == ["first", "below", "above"]
    first = rows[start]["ahead"]
    assert (first[1], first[3], first[6]) == ("-30.00", "10.00", None)  # −20 y +20 contra +10
    assert rows[start]["waiting"] == [6]
    assert rows[start + timedelta(20)]["ahead"][3] == "40.00"  # +50 contra +10
    one, three, six = found["horizons"]
    assert (one["count"], one["waiting"]) == (3, 0)
    assert (three["count"], three["beat"], three["beat_pct"], three["median_points"]) == (3, 2, "67", "10.00")
    assert three["difference"] == "42.00"  # 10 % de 100 y 40 % de 80; la tercera empata
    assert three["kinds"]["below"]["count"] == 1 and (six["count"], six["waiting"]) == (0, 3)
    assert six["beat_pct"] is None


def test_mismo_riesgo_y_mezcla():
    rng, day = random.Random(3), date(2025, 1, 1)
    market = [rng.gauss(0.0005, 0.01) for _ in range(500)]
    prices, steps = [100.0], []
    for i, m in enumerate(market):
        prices.append(prices[-1] * (1 + m))
        steps.append((day + timedelta(i), D(str(1 + 2 * m + 0.001)), D(0)))
    found = market_adjusted(steps, prices)["all"]
    # La cartera es dos veces el índice y 0.1 % diario más: eso es justo lo que queda, sin margen de duda.
    assert found["beta"] == "2.00" and found["clear"] and found["days"] == 500
    assert D(found["annual_low_pct"]) <= D("25.2") <= D(found["annual_high_pct"])
    assert market_adjusted(steps, prices)["year"]["days"] == 365
    none, *_, whole = found["blend"]
    assert none["twr_pct"] == found["own_pct"] and whole["twr_pct"] == found["index_pct"]
    assert D(whole["worst_fall_pct"]) > D(none["worst_fall_pct"])
    assert market_adjusted(steps[:40], prices[:41])["all"] is None  # muy pocos días
    assert market_adjusted(steps, None) is None


def test_con_ruido_puro_no_se_afirma_ventaja():
    rng = random.Random(5)
    prices, steps = [100.0], []
    for i in range(300):
        m = rng.gauss(0, 0.01)
        prices.append(prices[-1] * (1 + m))
        steps.append((date(2025, 1, 1) + timedelta(i), D(str(1 + m + rng.gauss(0, 0.01))), D(0)))
    assert market_adjusted(steps, prices)["all"]["clear"] is False


def test_una_parte_fija_en_el_fondo_es_proporcional(acc):
    days = [date(2026, 1, 5), date(2026, 7, 1)]
    a = series("AAA", dict(zip(days, (100, 150), strict=True)))
    series("VOO", dict(zip(days, (100, 110), strict=True)))
    record_buy(account=acc, instrument=a, quantity=D(10), price=D(100), executed_at=at(days[0]))
    record_price(a, D(150), "MANUAL", NOW)
    blend = versus_index(acc.owner)["blend"]
    assert [(b["index_share"], b["gain"], b["extra"]) for b in blend] == [
        (0, "500.00", "0.00"), (30, "380.00", "-120.00"), (50, "300.00", "-200.00"), (100, "100.00", "-400.00"),
    ]  # fmt: skip


def test_lo_que_falta_se_dice_y_no_se_inventa(acc):
    assert versus_index(acc.owner)["available"] is False
    days = [date(2025, 6, 2), date(2026, 7, 1)]
    a = series("AAA", dict.fromkeys(days, 100))  # sin cierre al final de 2025
    record_buy(account=acc, instrument=a, quantity=D(1), price=D(100), executed_at=at(days[0]))
    record_price(a, D(130), "MANUAL", NOW)
    found = versus_index(acc.owner)
    assert "faltan cierres de VOO" in found["years_reason"] and found["years"] == []
    assert found["blend"] is None and "VOO" in found["decisions"]["reason"]
    series("VOO", dict.fromkeys([*days, date(2025, 12, 31)], 100))
    y2025, y2026 = versus_index(acc.owner)["years"]
    assert y2025["missing"] == y2026["missing"] == ["AAA"] and y2026["versus"] is None


def test_un_saldo_de_apertura_no_se_reparte_por_anios(acc):
    days = [date(2026, 1, 5), date(2026, 7, 1)]
    a = series("AAA", dict.fromkeys(days, 100))
    series("VOO", dict.fromkeys(days, 100))
    record_buy(
        account=acc, instrument=a, quantity=D(1), price=D(100), executed_at=at(days[0]),
        origin=Transaction.Origin.OPENING,
    )  # fmt: skip
    record_price(a, D(130), "MANUAL", NOW)
    assert "saldo de apertura" in versus_index(acc.owner)["years_reason"]


def test_la_api_exige_sesion_y_solo_muestra_lo_propio(acc):
    assert APIClient().get(URL).status_code in (401, 403)
    client, other = APIClient(), get_user_model().objects.create_user("otra", password="x")
    days = [date(2026, 1, 5), date(2026, 7, 1)]
    a = series("AAA", dict.fromkeys(days, 100))
    record_buy(account=acc, instrument=a, quantity=D(1), price=D(100), executed_at=at(days[0]))
    client.force_authenticate(other)
    assert client.get(URL).json() == {"available": False, "reason": "Tu libro no tiene compras en dólares."}
    client.force_authenticate(acc.owner)
    assert client.get(URL).json()["rows"][0]["ticker"] == "AAA"
