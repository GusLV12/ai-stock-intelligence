"""Ajustes no secretos desde la pantalla: mandan sobre el entorno y se respetan en toda la app. Sin red."""

from io import StringIO

import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.management import CommandError, call_command
from rest_framework.test import APIClient

from modules.assistant.api import get_client
from modules.assistant.ollama import OllamaClient, OllamaError
from modules.core import preferences
from modules.core.models import ServerPreference
from modules.pricing.providers import YahooProvider

URL = "/api/v1/settings/preferences"


@pytest.fixture
def client(db, monkeypatch):
    cache.clear()
    for name in (*preferences.NAMES, "TWELVE_DATA_API_KEY", "BANXICO_TOKEN", "OLLAMA_ALLOW_REMOTE"):
        monkeypatch.delenv(name, raising=False)
    c = APIClient()
    c.force_login(get_user_model().objects.create_user("ana", password="x"))
    return c


def cuerpo(**cambios):
    return {"yahoo": True, "auto_refresh": True, "ollama_model": "qwen3:1.7b", **cambios}


def test_lo_guardado_manda_sobre_el_entorno_y_se_puede_deshacer(client, monkeypatch):
    monkeypatch.setenv("YAHOO_FALLBACK", "false")
    monkeypatch.setenv("OLLAMA_MODEL", "del-entorno")
    antes = client.get("/api/v1/settings").json()["preferences"]
    assert antes == {"yahoo": False, "auto_refresh": True, "ollama_model": "del-entorno", "changed": False}
    r = client.post(URL, cuerpo(auto_refresh=False, ollama_model="qwen3:4b"), format="json")
    assert r.status_code == 200
    assert r.json() == {"yahoo": True, "auto_refresh": False, "ollama_model": "qwen3:4b", "changed": True}
    assert get_client().model == "qwen3:4b"
    filas = {x["variable"]: x for x in client.get("/api/v1/settings").json()["configuration"]}
    assert filas["YAHOO_FALLBACK"]["configured"] and not filas["MARKET_AUTO_REFRESH"]["configured"]
    assert "qwen3:4b" in filas["OLLAMA_MODEL"]["detail"]
    assert client.delete(URL).json() == antes
    assert not ServerPreference.objects.exists() and get_client().model == "del-entorno"


@pytest.mark.parametrize("modelo", ["", "a b", "../x", "http://x", "x" * 101, "qwen3:480b-cloud", "x:cloud"])
def test_modelos_invalidos_o_en_la_nube_se_rechazan(client, modelo):
    assert client.post(URL, cuerpo(ollama_model=modelo), format="json").status_code == 400
    assert not ServerPreference.objects.exists()


def test_faltan_datos_no_cambia_nada(client):
    assert client.post(URL, {"yahoo": False}, format="json").status_code == 400
    assert not ServerPreference.objects.exists()


def test_un_modelo_en_la_nube_exige_permiso_expreso(monkeypatch):
    monkeypatch.delenv("OLLAMA_ALLOW_REMOTE", raising=False)
    with pytest.raises(OllamaError, match="nube"):
        OllamaClient(model="gpt-oss:120b-cloud")
    monkeypatch.setenv("OLLAMA_ALLOW_REMOTE", "true")
    assert OllamaClient(model="gpt-oss:120b-cloud").model == "gpt-oss:120b-cloud"


def test_yahoo_desactivado_no_se_consulta_en_ninguna_parte(client, monkeypatch):
    def prohibido(*args, **kwargs):
        raise AssertionError("se intentó usar Yahoo")

    monkeypatch.setattr(YahooProvider, "__init__", prohibido)
    monkeypatch.setattr("modules.technical.search_api.http_get_json", prohibido)
    client.post(URL, cuerpo(yahoo=False), format="json")
    assert client.post("/api/v1/market/fx/refresh").json() == {"updated": False}
    assert client.post("/api/v1/market/prices/refresh").json() == {"updated": 0}
    r = client.get("/api/v1/technical/market-search", {"q": "nvidia"}).json()
    assert r == {"results": [], "warnings": [preferences.YAHOO_OFF]}
    r = client.post("/api/v1/technical/portfolio-history-refresh")
    assert r.status_code == 503 and r.json()["detail"] == preferences.YAHOO_OFF
    for comando in ("refresh_price_history", "load_research_universe"):
        with pytest.raises(CommandError, match="Yahoo está desactivado"):
            call_command(comando, stdout=StringIO())
    out = StringIO()
    call_command("refresh_market_data", stdout=out)
    assert out.getvalue().count("omitido") == 2
