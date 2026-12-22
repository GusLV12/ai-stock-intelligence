"""Cuentas de inversión: aislamiento por usuario y datos válidos. Datos ficticios."""

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from .models import InvestmentAccount

URL = "/api/v1/accounts"


def _client(name):
    api = APIClient(raise_request_exception=False)
    api.force_authenticate(get_user_model().objects.create_user(name, password="x"))
    return api


@pytest.fixture
def client(db):
    return _client("titular")


def _post(client, **body):
    return client.post(URL, {"name": "GBM", "broker": "GBM_USA", **body}, format="json")


def test_la_moneda_se_guarda_en_mayusculas_y_por_defecto_es_usd(client):
    assert _post(client, base_currency=" mxn ").json()["base_currency"] == "MXN"
    assert _post(client, name="Otra").json()["base_currency"] == "USD"


@pytest.mark.parametrize(
    "malo",
    [
        {"base_currency": "US"},
        {"base_currency": "$$$"},
        {"base_currency": ""},
        {"name": "  "},
        {"broker": "X"},
    ],
)
def test_datos_invalidos_no_crean_la_cuenta(client, malo):
    assert _post(client, **malo).status_code == 400
    assert not InvestmentAccount.objects.exists()


def test_el_dueno_es_siempre_quien_la_crea(client):
    otro = _client("otro")
    propia = _post(client, owner=otro.handler._force_user.id).json()["id"]
    assert InvestmentAccount.objects.get(pk=propia).owner.username == "titular"
    assert otro.get(URL).json() == [] and otro.get(f"{URL}/{propia}").status_code == 404
    assert _post(otro).status_code == 201  # el nombre solo es único por usuario


def test_no_se_puede_cambiar_ni_borrar_por_la_api(client):
    pk = _post(client).json()["id"]
    assert client.delete(f"{URL}/{pk}").status_code == 405
    assert client.patch(f"{URL}/{pk}", {"name": "Z"}, format="json").status_code == 405
