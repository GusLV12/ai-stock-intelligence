"""Regresiones de los riesgos que `docs/qa/auditoria-modulos.md` dejó sin reproducir."""

import random
from datetime import date, timedelta
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from modules.fundamentals.multiples import ratios
from modules.instruments.models import Instrument
from modules.intelligence import risk
from modules.valuations.engine import ValuationError
from modules.valuations.fair_value import parse_dcf


@pytest.fixture
def client(db):
    c = APIClient()
    c.force_authenticate(get_user_model().objects.create_user("audita"))
    return c


def _create(client, *tickers, market="NMS"):
    ids = [{"kind": "TICKER", "value": t} for t in tickers]
    body = {"asset_class": "STOCK", "name": "A", "market": market, "identifiers": ids}
    return client.post("/api/v1/instruments", body, format="json")


def test_emisora_repetida_en_el_mismo_mercado_se_rechaza(client):
    assert _create(client, "AAA").status_code == 201
    assert _create(client, "aaa").status_code == 400
    assert _create(client, "AAA", market="MEX").status_code == 201


def test_identificador_repetido_en_la_peticion_no_deja_una_emisora_a_medias(client):
    assert _create(client, "BBB", "bbb").status_code == 400
    assert not Instrument.objects.exists()


def test_beneficio_de_diversificar_compara_las_mismas_fechas():
    rng, series = random.Random(4), {}
    for ticker, first in (("A", 0), ("B", 220)):
        price, bars = 100.0, []
        for k in range(300):
            price *= 1 + rng.gauss(0, 0.002 if k < 220 else 0.03)
            if k >= first:
                bars.append((date(2026, 1, 1) + timedelta(k), price))
        series[ticker] = bars
    assert risk.analyze(series, {"A": 0.9, "B": 0.1})["portfolio"]["diversification_benefit"] >= 0


def test_roe_no_promedia_un_capital_anterior_negativo():
    base = {"equity": D(100), "net_income": D(10), "shares_outstanding": D(10)}
    assert ratios(D(10), {**base, "equity_prev": D(-90)})["roe"] == D("10.00")
    assert ratios(D(10), {**base, "equity_prev": D(60)})["roe"] == D("12.50")


def test_los_anios_con_decimales_se_rechazan_en_vez_de_recortarse():
    block = {"fcff_base": 1, "growth": 0, "wacc": "0.1", "terminal_growth": 0, "diluted_shares": 1}
    assert parse_dcf({**block, "years": "5.0"})["years"] == 5
    with pytest.raises(ValuationError, match="entero"):
        parse_dcf({**block, "years": 5.7})
