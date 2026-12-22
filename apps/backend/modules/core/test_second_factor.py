import base64
from io import StringIO
from types import SimpleNamespace

import pytest
from cryptography.hazmat.primitives.hashes import SHA1
from cryptography.hazmat.primitives.twofactor.totp import TOTP
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.management import call_command
from django.test import Client
from rest_framework.test import APIClient

from modules.core import second_factor as sf
from modules.core.models import RecoveryCode, SecondFactor

CLAVE = "clave-larga-123"
AHORA = 1_800_000_000


@pytest.fixture
def reloj(monkeypatch):
    estado = {"t": AHORA}
    monkeypatch.setattr(sf, "time", SimpleNamespace(time=lambda: estado["t"]))
    return estado


@pytest.fixture
def user(db, reloj):
    cache.clear()
    return get_user_model().objects.create_superuser("ana", password=CLAVE)


def codigo(secreto, t):
    return TOTP(base64.b32decode(secreto), 6, SHA1(), 30).generate(t).decode()


def activar(user, reloj):
    secreto = sf.start(user)["secret"]
    recuperacion = sf.confirm(user, codigo(secreto, reloj["t"]))
    reloj["t"] += 60
    return secreto, recuperacion


def entrar(**extra):
    cache.clear()  # el límite por IP se prueba aparte
    client = APIClient()
    return client, client.post("/api/v1/auth/login", {"username": "ana", "password": CLAVE, **extra})


def test_vector_oficial_rfc_6238():
    secreto = base64.b32encode(b"12345678901234567890").decode()
    assert codigo(secreto, 59) == "287082" and codigo(secreto, 1111111109) == "081804"


def test_sin_activarlo_se_entra_igual(user):
    client, r = entrar()
    assert r.status_code == 200 and client.get("/api/v1/auth/me").status_code == 200
    # Una clave generada pero sin confirmar tampoco puede dejarte fuera.
    sf.start(user)
    assert entrar()[1].status_code == 200


def test_activado_pide_el_codigo_y_no_abre_sesion_sin_el(user, reloj):
    secreto, _ = activar(user, reloj)
    client, r = entrar()
    assert r.status_code == 202 and r.json() == {"second_factor_required": True}
    assert client.get("/api/v1/auth/me").status_code in (401, 403)
    client, r = entrar(code="000000")
    assert r.status_code == 400 and client.get("/api/v1/auth/me").status_code in (401, 403)
    client, r = entrar(code=codigo(secreto, reloj["t"]))
    assert r.status_code == 200 and client.get("/api/v1/auth/me").status_code == 200


def test_con_la_contrasena_mal_no_se_sabe_que_hay_segundo_factor(user, reloj):
    activar(user, reloj)
    cache.clear()
    a = APIClient().post("/api/v1/auth/login", {"username": "ana", "password": "mal", "code": "123456"})
    b = APIClient().post("/api/v1/auth/login", {"username": "nadie", "password": "mal"})
    assert a.status_code == b.status_code == 400 and a.json() == b.json()


def test_un_codigo_no_se_usa_dos_veces_ni_uno_anterior(user, reloj):
    secreto, _ = activar(user, reloj)
    previo, actual = codigo(secreto, reloj["t"] - 30), codigo(secreto, reloj["t"])
    assert entrar(code=actual)[1].status_code == 200
    assert entrar(code=actual)[1].status_code == 400
    assert entrar(code=previo)[1].status_code == 400


def test_tolera_medio_minuto_pero_no_mas(user, reloj):
    secreto, _ = activar(user, reloj)
    assert entrar(code=codigo(secreto, reloj["t"] + 90))[1].status_code == 400
    assert entrar(code=codigo(secreto, reloj["t"] + 30))[1].status_code == 200


def test_cinco_fallos_bloquean_aunque_el_codigo_sea_bueno(user, reloj):
    secreto, recuperacion = activar(user, reloj)
    for _ in range(5):
        r = entrar(code="000000")[1]
    assert "15 minutos" in r.json()["detail"]
    assert entrar(code=codigo(secreto, reloj["t"]))[1].status_code == 400
    assert entrar(code=recuperacion[0])[1].status_code == 400
    SecondFactor.objects.update(locked_until=None)
    assert entrar(code=codigo(secreto, reloj["t"]))[1].status_code == 200


def test_codigo_de_recuperacion_sirve_una_vez_y_se_guarda_como_hash(user, reloj):
    _, recuperacion = activar(user, reloj)
    assert len(set(recuperacion)) == 8
    guardados = set(RecoveryCode.objects.values_list("digest", flat=True))
    assert not guardados & {c.replace("-", "") for c in recuperacion}
    escrito = recuperacion[0].lower().replace("-", " ")
    assert entrar(code=escrito)[1].status_code == 200
    assert entrar(code=recuperacion[0])[1].status_code == 400
    assert RecoveryCode.objects.count() == 7


def test_el_secreto_va_cifrado_y_si_cambia_la_clave_queda_la_recuperacion(user, reloj, settings):
    secreto, recuperacion = activar(user, reloj)
    assert secreto not in SecondFactor.objects.get().secret
    settings.SECRET_KEY = "otra-clave-del-servidor"
    assert entrar(code=codigo(secreto, reloj["t"]))[1].status_code == 400
    assert entrar(code=recuperacion[1])[1].status_code == 200


def test_activar_y_desactivar_desde_ajustes(user, reloj):
    client = APIClient()
    client.force_login(user)
    base = "/api/v1/settings/second-factor"
    assert client.get("/api/v1/settings").json()["second_factor"] == {"enabled": False, "recovery_left": 0}
    assert client.post(f"{base}/start", {"password": "mal"}).status_code == 400
    assert not SecondFactor.objects.exists()
    r = client.post(f"{base}/start", {"password": CLAVE})
    assert r.status_code == 200 and r["Cache-Control"] == "no-store"
    secreto = r.json()["secret"]
    assert r.json()["uri"].startswith("otpauth://totp/") and secreto in r.json()["uri"]
    assert client.post(f"{base}/confirm", {"code": "000000"}).status_code == 400
    r = client.post(f"{base}/confirm", {"code": codigo(secreto, reloj["t"])})
    assert r.status_code == 200 and len(r.json()["recovery_codes"]) == 8
    ajustes = client.get("/api/v1/settings")
    assert ajustes.json()["second_factor"] == {"enabled": True, "recovery_left": 8}
    assert secreto not in ajustes.content.decode()
    cache.clear()
    reloj["t"] += 60
    # Con el segundo factor activo no se puede sustituir la clave sin desactivarlo antes.
    assert client.post(f"{base}/start", {"password": CLAVE}).status_code == 400
    assert client.post(f"{base}/disable", {"password": CLAVE, "code": "000000"}).status_code == 400
    bueno = codigo(secreto, reloj["t"])
    assert client.post(f"{base}/disable", {"password": "mal", "code": bueno}).status_code == 400
    assert client.post(f"{base}/disable", {"password": CLAVE, "code": bueno}).status_code == 200
    assert not SecondFactor.objects.exists() and not RecoveryCode.objects.exists()


def test_los_cambios_tienen_limite_de_intentos(user):
    client = APIClient()
    client.force_login(user)
    codes = [
        client.post("/api/v1/settings/second-factor/start", {"password": "mal"}).status_code for _ in range(6)
    ]
    assert codes == [400] * 5 + [429]


def test_el_panel_de_administracion_no_se_salta_el_segundo_factor(user, reloj):
    datos = {"username": "ana", "password": CLAVE, "next": "/admin/"}
    assert Client().post("/admin/login/", datos).status_code == 302
    activar(user, reloj)
    client = Client()
    r = client.post("/admin/login/", datos)
    assert r.status_code == 200 and "segundo factor" in r.content.decode()
    assert client.get("/admin/").status_code == 302


def test_comando_de_emergencia(user, reloj):
    activar(user, reloj)
    out = StringIO()
    call_command("disable_second_factor", "ana", stdout=out)
    assert "desactivado" in out.getvalue()
    assert entrar()[1].status_code == 200
