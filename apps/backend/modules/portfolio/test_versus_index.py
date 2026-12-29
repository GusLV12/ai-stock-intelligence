"""«Yo contra el S&P 500»: por año, por compra, con el mismo riesgo y con una parte en el índice. Datos ficticios."""

import math
import random
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D
from statistics import linear_regression

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from modules.accounts.models import InvestmentAccount
from modules.instruments.models import Instrument, InstrumentIdentifier
from modules.portfolio.models import CashEvent, Transaction
from modules.portfolio.services import record_buy, record_sell, record_split
from modules.pricing.history_models import DailyClose
from modules.pricing.services import record_price

from .market_adjusted import market_adjusted
from .test_history import read_from_pdf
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


def test_un_cierre_atrasado_se_compara_con_el_fondo_de_su_mismo_dia(acc):
    start = date(2026, 1, 5)
    # La acción deja de tener cierres el 1 de febrero y el fondo salta el 3: ese salto no es de este plazo.
    a = series("AAA", {d: 100 for d in daily(start, lambda i: 0) if d <= date(2026, 2, 1)})
    series("VOO", daily(start, lambda i: 100 if start + timedelta(i) < date(2026, 2, 3) else 150))
    record_buy(account=acc, instrument=a, quantity=D(1), price=D(100), executed_at=at(start))
    found = versus_index(acc.owner)["decisions"]
    assert found["rows"][0]["ahead"][1] == "0.00"
    assert found["horizons"][0]["beat"] == 0  # un empate no es ganar
    assert found["unknown"] == ["AAA"]  # a 3 meses ya no hay cierre


@pytest.mark.parametrize("fresh", [True, False])
def test_un_split_registrado_no_mezcla_bases(acc, fresh):
    days = [date(2025, 6, 2), date(2025, 12, 31), date(2026, 3, 2), date(2026, 7, 1)]
    a = series(
        "AAA", dict(zip(days, (50, 60, 65, 70), strict=True)) if fresh else {days[0]: 100, days[1]: 120}
    )
    series("VOO", dict.fromkeys(days, 100))
    record_buy(account=acc, instrument=a, quantity=D(1), price=D(100), executed_at=at(days[0]))
    record_split(account=acc, instrument=a, ratio=D(2), effective_at=at(date(2026, 2, 2)))
    record_price(a, D(70), "MANUAL", NOW)
    found = versus_index(acc.owner)
    if fresh:
        assert [y["own"] for y in found["years"]] == ["20.00", "20.00"]
    else:  # sus cierres son de antes del split: no se valora en vez de contar el doble de títulos
        assert [y["missing"] for y in found["years"]] == [["AAA"], ["AAA"]]


def test_una_compra_con_cierres_de_antes_del_split_no_se_mide(acc):
    start = date(2026, 1, 5)
    a = series("AAA", {d: 100 for d in daily(start, lambda i: 0) if d < date(2026, 3, 1)})
    series("VOO", daily(start, lambda i: 100))
    buy(acc, a, 1, 100, start)
    assert versus_index(acc.owner)["decisions"]["horizons"][0]["count"] == 1
    record_split(account=acc, instrument=a, ratio=D(2), effective_at=at(date(2026, 3, 2)))
    found = versus_index(acc.owner)["decisions"]
    assert found["horizons"][0]["count"] == 0 and found["unknown"] == ["AAA"]


def test_los_anios_suman_la_ganancia_con_operaciones_al_azar(acc):
    rng, start = random.Random(23), date(2024, 10, 1)
    closes = {
        t: daily(start, lambda i, k=k: round(50 * k + 20 * random.Random(i * k).random(), 2))
        for k, t in enumerate(("AAA", "BBB", "CCC"), 1)
    }
    series("VOO", daily(start, lambda i: round(100 + 5 * random.Random(-i).random(), 2)))
    stocks, held = {t: series(t, c) for t, c in closes.items()}, dict.fromkeys(closes, 0)
    for day in sorted(closes["AAA"])[:-1:5]:
        t = rng.choice(list(stocks))
        # El precio de la operación no es el del cierre de ese día.
        price = D(str(round(closes[t][day] * rng.uniform(0.97, 1.03), 2)))
        if held[t] and rng.random() < 0.45:
            n = rng.randint(1, held[t])
            record_sell(
                account=acc,
                instrument=stocks[t],
                quantity=D(n),
                price=price,
                executed_at=at(day),
                fees=D("0.10"),
            )
            held[t] -= n
        else:
            n = rng.randint(1, 4)
            record_buy(
                account=acc,
                instrument=stocks[t],
                quantity=D(n),
                price=price,
                executed_at=at(day),
                fees=D("0.10"),
            )
            held[t] += n
    for t, ins in stocks.items():
        record_price(ins, D(str(closes[t][NOW.date()])), "MANUAL", NOW)
    found = versus_index(acc.owner)
    assert abs(sum(D(y["own"]) for y in found["years"]) - D(found["totals"]["total"])) <= D("0.03")
    this_year = sum(D(r["year"] or 0) for r in found["rows"])
    assert abs(this_year - D(found["years"][-1]["versus"])) <= D("0.03")


def buy(acc, ins, quantity, price, day, **extra):
    return record_buy(
        account=acc, instrument=ins, quantity=D(quantity), price=D(str(price)), executed_at=at(day), **extra
    )


def test_lo_operado_el_31_de_diciembre_cuenta_en_su_anio(acc):
    start, end = date(2025, 6, 2), date(2025, 12, 31)
    a, b = series("AAA", {start: 100, end: 120}), series("BBB", {end: 110, NOW.date(): 130})
    series("VOO", dict.fromkeys((start, end, NOW.date()), 100))
    buy(acc, a, 1, 100, start)
    record_sell(account=acc, instrument=a, quantity=D(1), price=D(125), executed_at=at(end))
    buy(acc, b, 1, 100, end)
    record_price(b, D(130), "MANUAL", NOW)
    # AAA vendida a 125 y no a su cierre; BBB va de 100 a 110 ese día y a 130 al año siguiente.
    assert [y["own"] for y in versus_index(acc.owner)["years"]] == ["35.00", "20.00"]


def test_un_fin_de_anio_sin_cierre_usa_el_fondo_del_mismo_dia(acc):
    start, jump = date(2025, 12, 1), date(2025, 12, 29)
    closes = daily(start, lambda i: 110 if start + timedelta(i) >= jump else 100)
    a = series("AAA", {d: p for d, p in closes.items() if not date(2025, 12, 27) <= d <= date(2026, 1, 2)})
    series("VOO", closes)
    buy(acc, a, 10, 100, start)
    record_price(a, D(110), "MANUAL", NOW)
    # Los dos suben lo mismo: no hay ventaja en ningún año.
    assert [(y["own"], y["versus"]) for y in versus_index(acc.owner)["years"]] == [
        ("0.00", "0.00"),
        ("100.00", "0.00"),
    ]


def test_comprar_tras_el_ultimo_cierre_del_anio_no_retrocede_en_el_fondo(acc):
    start, last = date(2025, 12, 1), date(2025, 12, 27)
    a = series("AAA", {d: 100 for d in daily(start, lambda i: 0) if d <= last or d > date(2026, 1, 4)})
    series("VOO", daily(start, lambda i: 100 if start + timedelta(i) <= last else 110))
    buy(acc, a, 1, 100, date(2025, 12, 30))
    record_price(a, D(100), "MANUAL", NOW)
    assert [y["index"] for y in versus_index(acc.owner)["years"]] == ["0.00", "0.00"]


def test_el_anio_en_curso_acaba_en_el_ultimo_cierre_del_fondo(acc):
    start, yesterday = date(2025, 11, 3), NOW.date() - timedelta(1)
    past = {d: p for d, p in daily(start, lambda i: 100 + i % 7).items() if d <= yesterday}
    a = series("AAA", past)
    series("VOO", past)
    buy(acc, a, 10, past[start], start)
    record_price(a, D(50), "MANUAL", NOW)  # hoy se desploma y el fondo todavía no tiene cierre
    found = versus_index(acc.owner)
    assert found["totals"]["versus"] == "0.00" and [y["versus"] for y in found["years"]] == ["0.00", "0.00"]
    assert abs(sum(D(y["own"]) for y in found["years"]) - D(found["totals"]["total"])) <= D("0.01")
    assert found["blend"][0]["gain"] == found["totals"]["total"] and found["rows"][0]["year"] == "0.00"


def test_comprar_un_dia_sin_cierre_parte_del_fondo_de_ese_dia(acc):
    start = date(2026, 1, 5)
    closes = daily(start, lambda i: 100 if i < 2 else 105)
    a = series("AAA", {d: p for d, p in closes.items() if d not in (date(2026, 1, 7), date(2026, 1, 8))})
    series("VOO", closes)
    buy(acc, a, 1, 105, date(2026, 1, 8))
    assert versus_index(acc.owner)["decisions"]["rows"][0]["ahead"][1] == "0.00"


def test_comision_dividendos_y_retencion(acc):
    start, paid = date(2026, 1, 5), date(2026, 1, 20)
    a, voo = series("AAA", daily(start, lambda i: 100)), series("VOO", daily(start, lambda i: 100))
    DailyClose.objects.filter(instrument=a, date__lt=paid).update(adj_close=D(95))
    DailyClose.objects.filter(instrument=voo, date__lt=paid).update(adj_close=D(98))
    buy(acc, a, 1, 100, start, fees=D(1))
    buy(acc, a, 1, 100, start + timedelta(1), fees=D(1))
    for kind, amount in (("DIVIDEND", 10), ("WITHHOLDING", 3)):
        CashEvent.objects.create(
            account=acc, instrument=a, kind=kind, amount=D(amount), currency="USD", occurred_at=at(paid)
        )
    record_price(a, D(100), "MANUAL", NOW)
    found = versus_index(acc.owner)
    assert found["years"][0]["own"] == "5.00"  # 10 − 3 de retención − 2 de comisión
    second, first = found["decisions"]["rows"]
    assert first["ahead"][1] == "2.18"  # 100/101 × 100/95 contra 100/98
    assert second["kind"] == "above"  # al mismo costo no es «por debajo»


def test_vender_una_parte_no_cambia_el_costo_promedio(acc):
    start = date(2026, 1, 5)
    a = series("AAA", daily(start, lambda i: 100 if i < 10 else 200))
    series("VOO", daily(start, lambda i: 100))
    buy(acc, a, 2, 100, start)
    buy(acc, a, 2, 200, start + timedelta(10))
    record_sell(account=acc, instrument=a, quantity=D(2), price=D(200), executed_at=at(start + timedelta(20)))
    buy(acc, a, 1, 200, start + timedelta(30))  # el promedio sigue en 150
    assert [r["kind"] for r in versus_index(acc.owner)["decisions"]["rows"]] == ["above", "above", "first"]


def test_el_plazo_que_acaba_hoy_cuenta_y_un_empate_no_gana(acc):
    start = date(2026, 6, 1)
    a = series("AAA", daily(start, lambda i: 100 if i < 5 else 100.003))
    series("VOO", daily(start, lambda i: 100))
    buy(acc, a, 1, 100, start)
    one = versus_index(acc.owner)["decisions"]["horizons"][0]
    assert (one["count"], one["waiting"], one["beat"]) == (1, 0, 0)


def test_las_compras_de_los_pdf_pendientes_y_los_estimados(acc):
    start = date(2026, 1, 5)
    series("VOO", daily(start, lambda i: 100))
    a, b = (series(t, daily(start, lambda i: 95)) for t in ("AAA", "BBB"))
    buy(acc, a, 1, 100, start)
    buy(acc, a, 5, 75, date(2026, 5, 4), origin="SNAPSHOT")  # junta las de marzo: no pesa en el promedio
    buy(acc, a, 1, 90, date(2026, 6, 1))
    buy(acc, b, 5, 100, start, origin="SNAPSHOT")  # anterior a las de marzo: ya la tenías
    buy(acc, b, 3, 95, date(2026, 5, 4), origin="SNAPSHOT")
    for ticker in ("AAA", "BBB"):
        read_from_pdf(acc, ((3, 2), "BUY", 2, 95), ticker=ticker)
    before = Transaction.objects.count()
    rows = versus_index(acc.owner)["decisions"]["rows"]
    kinds = {t: [r["kind"] for r in reversed(rows) if r["ticker"] == t] for t in ("AAA", "BBB")}
    assert kinds == {"AAA": ["first", "below", "below"], "BBB": ["below"]}
    assert Transaction.objects.count() == before


def test_con_dos_cuentas_se_dice_por_que_no_hay_mismo_riesgo(acc):
    start = date(2026, 1, 5)
    a = series("AAA", daily(start, lambda i: 100 + i % 3))
    series("VOO", daily(start, lambda i: 100 + i % 5))
    buy(acc, a, 2, 100, start)
    record_sell(account=acc, instrument=a, quantity=D(1), price=D(100), executed_at=at(date(2026, 6, 30)))
    found = versus_index(acc.owner)
    assert found["adjusted"]["all"]["days"] > 60 and found["adjusted_reason"] is None
    InvestmentAccount.objects.create(owner=acc.owner, name="Otra", broker="GBM_USA")
    found = versus_index(acc.owner)
    assert found["adjusted"] is None and "una sola cuenta" in found["adjusted_reason"]


def test_dos_emisoras_con_el_mismo_ticker_no_se_confunden(acc):
    days = [date(2026, 1, 5), NOW.date()]
    series("VOO", dict.fromkeys(days, 100))
    for now in (150, 80):
        ins = series("AAA", dict(zip(days, (100, now), strict=True)))
        buy(acc, ins, 1, 100, days[0])
        record_price(ins, D(now), "MANUAL", NOW)
    assert sorted(r["year"] for r in versus_index(acc.owner)["rows"]) == ["-20.00", "50.00"]


@pytest.mark.parametrize(("drift", "clear"), [(-0.004, True), (-0.0008, False)])
def test_beta_intervalo_y_mezcla_contra_un_calculo_aparte(drift, clear):
    rng = random.Random(8)
    n, market = 80, []
    prices, steps, own = [100.0], [], []
    for i in range(n):
        m = rng.gauss(0.001, 0.01)
        r = 1.4 * m + drift + rng.gauss(0, 0.004)
        market.append(m)
        own.append(r)
        prices.append(prices[-1] * (1 + m))
        steps.append((date(2026, 1, 1) + timedelta(i), D(str(1 + r)), D(0)))
    found = market_adjusted(steps, prices)["all"]
    slope, intercept = linear_regression(market, own)
    rest = [r - intercept - slope * m for r, m in zip(own, market, strict=True)]
    margin = 1.96 * math.sqrt(sum(e * e for e in rest) / (n - 2)) / math.sqrt(n)
    grown = lambda xs: (math.prod(1 + x for x in xs) - 1) * 100
    near = lambda text, value: abs(float(text) - value) < 0.006
    assert near(found["beta"], slope)
    assert near(found["annual_low_pct"], (intercept - margin) * 25200)
    assert near(found["annual_high_pct"], (intercept + margin) * 25200)
    assert found["clear"] is clear  # añadir claramente menos también se distingue de la suerte
    same = grown(slope * m for m in market)
    assert near(found["same_risk_pct"], same) and near(found["extra_points"], grown(own) - same)
    for row in found["blend"]:
        share = row["index_share"] / 100
        mixed = [(1 - share) * r + share * m for r, m in zip(own, market, strict=True)]
        level = [math.prod(1 + x for x in mixed[:k]) for k in range(n + 1)]
        fall = min(b / a - 1 for k, a in enumerate(level) for b in level[k:])
        assert near(row["twr_pct"], grown(mixed)) and near(row["worst_fall_pct"], fall * 100)
    assert market_adjusted(steps[:60], prices[:61])["all"]["days"] == 60
    assert market_adjusted(steps[:59], prices[:60])["all"] is None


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
