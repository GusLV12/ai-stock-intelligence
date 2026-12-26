from datetime import UTC, date, datetime
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from modules.accounts.models import InvestmentAccount
from modules.imports.models import PositionSnapshot, SnapshotLine
from modules.instruments.models import Instrument, InstrumentIdentifier
from modules.portfolio.dashboard import build_dashboard, report_dashboard
from modules.portfolio.day_change import day_changes
from modules.portfolio.services import record_buy
from modules.pricing.history_models import DailyClose
from modules.pricing.services import record_price

THU, FRI, MON, TUE = date(2026, 12, 3), date(2026, 12, 4), date(2026, 12, 7), date(2026, 12, 8)


def stock(ticker, **closes):
    ins = Instrument.objects.create(asset_class="STOCK", name=ticker, quantity_scale=8)
    InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value=ticker)
    for day, price in closes.items():
        when = {"thu": THU, "fri": FRI, "mon": MON, "tue": TUE}[day]
        DailyClose.objects.create(
            instrument=ins, date=when, close=D(price), adj_close=D(price), currency="USD", provider="T"
        )
    return ins


def row(ins, price, day=TUE, hour=20, quantity=2, report=False, currency="USD"):
    return {
        "ticker": ins.name, "currency": currency, "instrument_id": ins.id, "quantity": D(quantity),
        "price": D(price), "observed_at": datetime(day.year, day.month, day.day, hour, tzinfo=UTC), "from_report": report,
    }  # fmt: skip


def one(*rows):
    changes, summary = day_changes(list(rows))
    return changes, summary["USD"]


@pytest.mark.django_db
def test_se_compara_con_la_sesion_anterior_aunque_ya_exista_el_cierre_de_hoy():
    a = stock("AAA", fri=90, mon=100, tue=109)
    b = stock("BBB", mon=50)
    changes, day = one(row(a, 110), row(b, 45, quantity=4))
    assert changes == [(D(20), D(10)), (D(-20), D(-10))]
    assert (day["date"], day["against"], day["change"], day["pct"]) == (TUE, MON, D(0), D(0))


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("price", "when", "hour", "report", "expected"),
    [
        (100, date(2026, 12, 5), 18, True, (FRI, THU, D(20))),  # sábado: es el cambio del viernes
        (100, date(2026, 12, 6), 18, False, (FRI, THU, D(20))),
        (
            100,
            MON,
            13,
            True,
            (FRI, THU, D(20)),
        ),  # lunes antes de abrir: el reporte trae el cierre del viernes
        (103, MON, 20, True, (MON, FRI, D(6))),
        (103, TUE, 3, False, (MON, FRI, D(6))),  # 3:00 UTC del martes: en Nueva York todavía es lunes
    ],
)
def test_fin_de_semana_y_antes_de_abrir(price, when, hour, report, expected):
    a = stock("AAA", thu=90, fri=100)
    changes, day = one(row(a, price, when, hour, report=report))
    assert (day["date"], day["against"], changes[0][0]) == expected


@pytest.mark.django_db
def test_sin_cierre_comparable_no_hay_total_a_medias():
    a, viejo, salto = stock("AAA", mon=100), stock("OLD"), stock("JMP", mon=100)
    DailyClose.objects.create(
        instrument=viejo, date=date(2026, 12, 1), close=D(10), currency="USD", provider="T"
    )
    changes, day = one(row(a, 101), row(viejo, 11), row(salto, 50), row(stock("NEW"), 5))
    assert changes[0] == (D(2), D(1)) and changes[1:] == [None, None, None]
    assert day["change"] is None and day["pct"] is None and day["missing"] == ["JMP", "NEW", "OLD"]


@pytest.mark.django_db
def test_un_precio_de_otra_sesion_no_se_suma():
    a, b = stock("AAA", fri=100, mon=100), stock("BBB", fri=10)
    changes, day = one(row(a, 101), row(b, 11, day=MON))
    assert changes == [(D(2), D(1)), None] and day["missing"] == ["BBB"] and day["change"] is None


@pytest.mark.django_db
def test_split_ya_visible_en_los_cierres():
    a = stock("AAA")
    for day, close, adj in ((FRI, 200, 100), (MON, 210, 105), (TUE, 106, 106)):
        DailyClose.objects.create(
            instrument=a, date=day, close=D(close), adj_close=D(adj), currency="USD", provider="T"
        )
    changes, day = one(row(a, "106.05"))
    assert changes[0][0] == D("2.10") and day["against"] == MON


@pytest.mark.django_db
def test_monedas_separadas_y_sin_datos():
    a, m = stock("AAA", mon=100), stock("MMM")
    _, summary = day_changes([row(a, 101), row(m, 5, currency="MXN")])
    assert summary["USD"]["change"] == D(2) and summary["MXN"] is None
    assert day_changes([]) == ([], {})


@pytest.mark.django_db
def test_el_libro_y_el_reporte_lo_incluyen():
    user = get_user_model().objects.create_user("ana", password="x")
    account = InvestmentAccount.objects.create(owner=user, name="GBM", broker="GBM_USA")
    a = stock("AAA", mon=100)
    when = datetime(2026, 12, 8, 20, tzinfo=UTC)
    record_buy(
        account=account,
        instrument=a,
        quantity=D(3),
        price=D(80),
        executed_at=datetime(2026, 12, 1, tzinfo=UTC),
    )
    record_price(a, D(98), "MANUAL", when)
    book = build_dashboard(user)
    day = book["totals_by_currency"]["USD"]["day"]
    assert (day["change"], day["pct"], book["positions"][0]["day_change_pct"]) == ("-6.00", "-2.00", "-2.00")

    snap = PositionSnapshot.objects.create(
        account=account, file_sha256="a" * 64, as_of=when, cash_amount=D(0)
    )
    SnapshotLine.objects.create(
        snapshot=snap,
        ticker="AAA",
        quantity=D(3),
        average_cost=D(80),
        market_price=D(102),
        market_value=D(306),
        raw=[],
    )
    SnapshotLine.objects.create(
        snapshot=snap,
        ticker="ZZZ",
        quantity=D(1),
        average_cost=D(1),
        market_price=D(1),
        market_value=D(1),
        raw=[],
    )
    report = report_dashboard(user)
    assert report["positions"][0]["day_change"] == "6.00" and report["positions"][1]["day_change"] is None
    assert report["totals_by_currency"]["USD"]["day"]["missing"] == ["ZZZ"]
    client = APIClient()
    client.force_authenticate(user)
    body = client.get("/api/v1/portfolio/dashboard?source=report").json()
    assert body["totals_by_currency"]["USD"]["day"]["date"] == "2026-12-08"
