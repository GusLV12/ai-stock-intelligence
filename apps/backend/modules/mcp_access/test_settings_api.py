"""Ajustes: estado sin secretos, sesiones y claves MCP. Sin red; todo ficticio."""

import json

import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from rest_framework.test import APIClient

from modules.accounts.models import InvestmentAccount
from modules.mcp_access.models import McpCredential
from modules.mcp_access.services import McpAuthError, authenticate

KEYS, SETTINGS = "/api/v1/settings/mcp-keys", "/api/v1/settings"
PASSWORD = "clave-ficticia-de-prueba"


@pytest.fixture
def ana(db):
    cache.clear()
    user = get_user_model().objects.create_user("ana", password=PASSWORD)
    account = InvestmentAccount.objects.create(owner=user, name="GBM", broker="GBM_USA")
    client = APIClient()
    assert client.login(username="ana", password=PASSWORD)
    return user, account, client


def body(account, **changes):
    base = {"name": "Portátil", "scopes": ["research:read"], "accounts": [account.id], "days": 30}
    return {**base, "password": PASSWORD, **changes}


def test_el_estado_no_revela_ningun_valor(ana, monkeypatch):
    secrets = {}
    for name in ("TWELVE_DATA_API_KEY", "BANXICO_TOKEN", "SEC_CONTACT", "BACKUP_KEY"):
        secrets[name] = f"valor-secreto-{name.lower()}"
        monkeypatch.setenv(name, secrets[name])
    monkeypatch.setenv("YAHOO_FALLBACK", "off")
    response = ana[2].get(SETTINGS)
    rows = {r["variable"]: r["configured"] for r in response.json()["configuration"]}
    assert all(rows[name] for name in secrets) and rows["YAHOO_FALLBACK"] is False
    assert not any(value in response.content.decode() for value in secrets.values())
    monkeypatch.setenv("BANXICO_TOKEN", " ")
    rows = {r["variable"]: r["configured"] for r in ana[2].get(SETTINGS).json()["configuration"]}
    assert rows["BANXICO_TOKEN"] is False


def test_una_direccion_de_ollama_invalida_no_rompe_la_pantalla(ana, monkeypatch):
    monkeypatch.setenv("OLLAMA_URL", "http://ejemplo.invalid:11434")
    row = next(r for r in ana[2].get(SETTINGS).json()["configuration"] if r["variable"] == "OLLAMA_MODEL")
    assert row["configured"] is False


def test_cerrar_las_demas_sesiones_conserva_la_actual_y_las_ajenas(ana):
    other = APIClient()
    other.login(username="ana", password=PASSWORD)
    get_user_model().objects.create_user("beto", password=PASSWORD)
    beto = APIClient()
    beto.login(username="beto", password=PASSWORD)
    assert ana[2].get(SETTINGS).json()["other_sessions"] == 1
    assert ana[2].post(f"{SETTINGS}/close-other-sessions").json() == {"closed": 1}
    assert other.get(SETTINGS).status_code in (401, 403)
    assert ana[2].get(SETTINGS).status_code == beto.get(SETTINGS).status_code == 200


def test_la_clave_se_muestra_una_vez_y_se_revoca(ana):
    _, account, client = ana
    created = client.post(KEYS, body(account), format="json")
    key = created.json()["key"]
    assert created.status_code == 201 and created["Cache-Control"] == "no-store"
    assert authenticate(key).name == "Portátil"
    listing = client.get(KEYS)
    assert key not in listing.content.decode() and "key_hash" not in json.dumps(listing.json())
    pk = listing.json()["keys"][0]["id"]
    assert client.post(f"{KEYS}/{pk}/revoke").json()["state"] == "revoked"
    with pytest.raises(McpAuthError):
        authenticate(key)


@pytest.mark.parametrize("changes", [
    {"password": "otra"}, {"password": ""}, {"scopes": []}, {"scopes": ["todo"]}, {"accounts": []},
    {"accounts": [999999]}, {"days": 0}, {"days": 366}, {"name": " "},
])  # fmt: skip
def test_datos_invalidos_no_crean_nada(ana, changes):
    assert ana[2].post(KEYS, body(ana[1], **changes), format="json").status_code == 400
    assert McpCredential.objects.count() == 0


def test_otro_usuario_no_ve_ni_revoca_ni_usa_cuentas_ajenas(ana):
    _, account, client = ana
    pk = client.post(KEYS, body(account), format="json").json()["id"]
    get_user_model().objects.create_user("beto", password=PASSWORD)
    beto = APIClient()
    beto.login(username="beto", password=PASSWORD)
    assert beto.get(KEYS).json()["keys"] == []
    assert beto.post(f"{KEYS}/{pk}/revoke").status_code == 404
    assert beto.post(KEYS, body(account), format="json").status_code == 400
    assert McpCredential.objects.get(pk=pk).revoked_at is None


def test_no_sirve_para_adivinar_la_contrasena(ana):
    codes = [ana[2].post(KEYS, body(ana[1], password="x"), format="json").status_code for _ in range(6)]
    assert codes == [400] * 5 + [429]
    assert ana[2].get(KEYS).status_code == 200  # leer no consume el límite
