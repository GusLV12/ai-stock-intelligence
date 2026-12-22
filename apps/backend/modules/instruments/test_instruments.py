"""Catálogo de emisoras: alta, símbolos y emisoras de investigación. Datos ficticios."""

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from .models import Instrument, InstrumentIdentifier

URL = "/api/v1/instruments"


@pytest.fixture
def client(db):
    api = APIClient(raise_request_exception=False)
    api.force_authenticate(get_user_model().objects.create_user("catalogo", password="x"))
    return api


def _post(client, ticker=None, **body):
    data = {"asset_class": "STOCK", "name": "Ficticia", "market": "NASDAQ", **body}
    if ticker is not None:
        data["identifiers"] = [{"kind": "TICKER", "value": ticker}]
    return client.post(URL, data, format="json")


def test_simbolo_y_moneda_se_guardan_en_mayusculas(client):
    body = _post(client, "abcd", currency="usd").json()
    assert body["currency"] == "USD"
    assert body["identifiers"] == [{"kind": "TICKER", "value": "ABCD"}]
    assert client.get("/api/v1/technical/liquidity?ticker=ABCD").status_code == 200


def test_el_id_de_proveedor_conserva_sus_minusculas(client):
    r = _post(client, identifiers=[{"kind": "PROVIDER", "value": "abc-Def"}])
    assert r.json()["identifiers"][0]["value"] == "abc-Def"


@pytest.mark.parametrize(
    "malo",
    [{"currency": "US"}, {"currency": "$$$"}, {"quantity_scale": 19}, {"quantity_scale": -1},
     {"asset_class": "BONO"}, {"ticker": "A B"}, {"ticker": ""}],
)  # fmt: skip
def test_datos_invalidos_no_crean_la_emisora(client, malo):
    assert _post(client, **malo).status_code == 400
    assert not Instrument.objects.exists()


def test_las_emisoras_de_investigacion_no_se_ven(client):
    oculta = Instrument.objects.create(asset_class="STOCK", name="Oculta", research_only=True)
    InstrumentIdentifier.objects.create(instrument=oculta, kind="TICKER", value="OCUL")
    assert client.get(URL).json() == []
    assert client.get(f"{URL}/{oculta.pk}").status_code == 404
