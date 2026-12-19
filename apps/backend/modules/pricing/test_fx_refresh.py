from datetime import UTC, datetime
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from .models import FxRate
from .providers import ProviderError, YahooProvider

URL = "/api/v1/market/fx/refresh"


@pytest.fixture
def client(db, monkeypatch):
    monkeypatch.delenv("BANXICO_TOKEN", raising=False)
    monkeypatch.delenv("MARKET_AUTO_REFRESH", raising=False)
    c = APIClient()
    c.force_authenticate(get_user_model().objects.create_user("ana", password="x"))
    return c


def test_trae_el_tipo_de_cambio_y_no_repite_la_consulta(client, monkeypatch):
    calls = []

    def fake(self):
        calls.append(1)
        return Decimal("20.01"), datetime.now(UTC)

    monkeypatch.setattr(YahooProvider, "fetch_fx", fake)
    first = client.post(URL).json()
    assert first["updated"] is True and first["rate"] == "20.01" and first["provider"] == YahooProvider.name
    assert client.post(URL).json() == {"updated": False}
    assert len(calls) == 1 and FxRate.objects.count() == 1


def test_si_el_proveedor_falla_no_inventa_un_dato(client, monkeypatch):
    def fake(self):
        raise ProviderError("caído", transient=True)

    monkeypatch.setattr(YahooProvider, "fetch_fx", fake)
    r = client.post(URL)
    assert r.status_code == 200 and r.json()["updated"] is False and "error" in r.json()
    assert FxRate.objects.count() == 0


def test_se_puede_apagar(client, monkeypatch):
    monkeypatch.setenv("MARKET_AUTO_REFRESH", "0")
    assert client.post(URL).json() == {"updated": False}


def test_los_precios_no_se_piden_dos_veces_seguidas(client, monkeypatch):
    calls = []

    def fake(chain):
        calls.append(1)
        return {"updated": ["AAA"], "failed": {}}

    monkeypatch.setattr("modules.pricing.api.refresh_prices", fake)
    assert client.post("/api/v1/market/prices/refresh").json() == {"updated": 1, "failed": 0}
    assert client.post("/api/v1/market/prices/refresh").json() == {"updated": 0}
    assert len(calls) == 1
