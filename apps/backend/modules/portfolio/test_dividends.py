"""Dividendos de los últimos 12 meses: datos ficticios con el resultado calculado a mano."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from modules.accounts.models import InvestmentAccount
from modules.instruments.models import Instrument, InstrumentIdentifier
from modules.portfolio.dividends import dividend_income, trailing_dividends
from modules.portfolio.models import CashEvent
from modules.portfolio.services import record_buy
from modules.pricing.history_models import DailyClose
from modules.pricing.models import MarketPrice
from modules.technical.models import TechnicalClose

END = date(2026, 12, 18)


def stock(ticker="AAA"):
    ins = Instrument.objects.create(asset_class="STOCK", name=ticker, quantity_scale=8)
    InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value=ticker)
    return ins


def series(ins, payments, *, close=100, days=380, provider="T", model=DailyClose, end=END):
    """Cierre fijo; el ajustado baja hacia atrás el importe de cada pago {día ex: dividendo}, como lo da el proveedor."""
    factor, rows = D(1), []
    for back in range(days):
        day = end - timedelta(days=back)
        rows.append(
            model(
                instrument=ins, date=day, close=D(close), adj_close=(close * factor).quantize(D("1e-10")),
                currency="USD", provider=provider,
            )
        )  # fmt: skip
        factor *= 1 - D(payments.get(day, 0)) / close
    model.objects.bulk_create(rows)


@pytest.fixture
def user(db):
    return get_user_model().objects.create_user("dividendos")


def buy(user, ins, quantity, price, now=100):
    account, _ = InvestmentAccount.objects.get_or_create(owner=user, name="GBM", broker="GBM_USA")
    moment = datetime(2026, 1, 5, 18, tzinfo=UTC)
    record_buy(account=account, instrument=ins, quantity=D(quantity), price=D(price), executed_at=moment)
    MarketPrice.objects.create(
        instrument=ins, price=D(now), currency="USD", provider="T", observed_at=datetime(2026, 12, 18, 21, tzinfo=UTC)
    )  # fmt: skip
    return account


def test_suma_los_pagos_del_ultimo_ano_y_los_compara_con_el_costo_y_el_valor(user):
    pays, not_pays = stock(), stock("BBB")
    outside, first = END - timedelta(days=365), END - timedelta(days=364)
    series(pays, {outside: 9, first: 1, date(2026, 6, 1): D("1.5")})
    series(not_pays, {})
    buy(user, pays, 10, 50)
    buy(user, not_pays, 5, 100)
    out = dividend_income(user)
    row = out["payers"][0]
    # 10 títulos × 2.50 = 25: 5 % de los 500 que costaron y 2.5 % de los 1000 que valen.
    assert (row["per_share"], row["payments"], row["income"]) == ("2.500", 2, "25.00")
    assert (row["yield_on_cost_pct"], row["yield_pct"], row["last_ex"]) == ("5.00", "2.50", date(2026, 6, 1))
    # El total cuenta también lo que no paga: 25 / 1000 y 25 / 1500.
    assert (out["income"], out["yield_on_cost_pct"], out["yield_pct"]) == ("25.00", "2.50", "1.67")
    assert out["without_dividends"] == ["BBB"] and out["not_evaluable"] == [] and out["as_of"] == END


def test_sin_datos_suficientes_no_hay_cifra_ni_porcentaje_parcial(user):
    pays, short, unadjusted = stock(), stock("BBB"), stock("CCC")
    series(pays, {date(2026, 6, 1): 1})
    series(short, {date(2026, 11, 2): 1}, days=100)
    series(unadjusted, {})
    DailyClose.objects.filter(instrument=unadjusted, date=date(2026, 5, 4)).update(adj_close=None)
    for ins in (pays, short, unadjusted, stock("DDD")):
        buy(user, ins, 1, 100)
    out = dividend_income(user)
    assert {r["ticker"]: r["reason"] for r in out["not_evaluable"]} == {
        "BBB": "falta un año de cierres",
        "CCC": "faltan cierres ajustados",
        "DDD": "falta un año de cierres",
    }
    assert out["income"] == "1.00" and out["yield_on_cost_pct"] is None and out["yield_pct"] is None


def test_un_split_a_medio_ajustar_no_se_toma_por_dividendo(db):
    ins = stock()
    series(ins, {date(2026, 6, 1): 75})
    assert "split" in trailing_dividends(ins.id)["reason"]


def test_el_redondeo_y_dos_descargas_distintas_no_crean_pagos(db):
    ins = stock()
    series(ins, {})
    # Lo anterior a junio se descargó antes de un pago: su ajustado quedó más alto.
    DailyClose.objects.filter(date__lt=date(2026, 6, 1)).update(adj_close=D(101))
    DailyClose.objects.filter(date=date(2026, 9, 1)).update(adj_close=D("99.999"))
    assert trailing_dividends(ins.id)["per_share"] == 0


def test_no_mezcla_proveedores(db):
    ins = stock()
    series(ins, {date(2026, 6, 1): 2})
    DailyClose.objects.create(
        instrument=ins, date=date(2026, 7, 1), close=D(100), currency="USD", provider="OTRO"
    )
    assert trailing_dividends(ins.id)["per_share"].quantize(D("0.001")) == 2


def test_lo_cobrado_por_ano_y_solo_lo_propio(user):
    ins = stock()
    series(ins, {})
    account = buy(user, ins, 1, 100)
    for kind, amount, year in (("DIVIDEND", 10, 2026), ("WITHHOLDING", 1, 2026), ("DIVIDEND", 4, 2025)):
        CashEvent.objects.create(
            account=account, instrument=ins, kind=kind, amount=D(amount), currency="USD",
            occurred_at=datetime(year, 3, 2, 18, tzinfo=UTC),
        )  # fmt: skip
    url = "/api/v1/portfolio/dividends"
    assert APIClient().get(url).status_code in (401, 403)
    client = APIClient()
    client.force_authenticate(user)
    assert client.get(url).json()["collected"] == [
        {"year": 2026, "gross": "10.00", "withheld": "1.00", "net": "9.00"},
        {"year": 2025, "gross": "4.00", "withheld": "0.00", "net": "4.00"},
    ]
    client.force_authenticate(get_user_model().objects.create_user("ajeno"))
    body = client.get(url).json()
    assert body["collected"] == [] and body["payers"] == [] and body["income"] is None


def test_el_calendario_repite_las_fechas_con_el_ultimo_importe_y_no_muestra_lo_que_ya_paso(user):
    pays, other = stock(), stock("BBB")
    series(pays, {date(2026, 1, 5): 1, date(2026, 6, 1): D("1.5")})
    series(other, {date(2026, 6, 10): 2})
    buy(user, pays, 10, 50)
    buy(user, other, 3, 50)
    months = dividend_income(user, today=END)["calendar"]
    assert [(m["month"], m["income"]) for m in months] == [
        ("2027-01", "15.00"),
        ("2027-05", "15.00"),
        ("2027-06", "6.00"),
    ]
    # 364 días después cae en el mismo día de la semana.
    assert months[0]["payments"] == [{"ticker": "AAA", "around": date(2027, 1, 4), "income": "15.00"}]
    # Con cierres viejos, lo que ya habría pasado no se anuncia como próximo.
    assert [m["month"] for m in dividend_income(user, today=date(2027, 6, 1))["calendar"]] == ["2027-06"]


def test_usa_la_serie_mas_reciente_sin_mezclarlas(db):
    ins, last = stock(), END + timedelta(days=6)
    series(ins, {END - timedelta(days=100): 1})
    # La de Técnico llega más lejos y trae un pago nuevo.
    series(ins, {END - timedelta(days=100): 1, last: 2}, model=TechnicalClose, end=last)
    found = trailing_dividends(ins.pk)
    assert (found["as_of"], found["payments"]) == (last, 2)
    assert found["per_share"].quantize(D("0.01")) == D("3.00")


def test_una_serie_reciente_pero_corta_no_quita_la_completa(db):
    ins = stock()
    series(ins, {END - timedelta(days=100): 1})
    series(ins, {}, model=TechnicalClose, end=END + timedelta(days=6), days=30)
    found = trailing_dividends(ins.pk)
    assert found["reason"] is None and found["as_of"] == END
