import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from .saved_screens import MAX_SAVED
from .screen_models import SavedScreen

URL = "/api/v1/screeners/saved"


def client_for(name):
    c = APIClient()
    c.force_authenticate(get_user_model().objects.create_user(name, password="x"))
    return c


@pytest.fixture
def ana(db):
    return client_for("ana")


def save(c, name="Calidad", **params):
    return c.post(URL, {"name": name, "params": params}, format="json")


def test_guarda_solo_los_filtros_usados_y_los_devuelve_exactos(ana):
    r = save(ana, "  Calidad  ", min_fscore="7", min_margin_of_safety="0.25", require_positive_fcf=True)
    assert r.status_code == 201
    [item] = ana.get(URL).json()
    assert item["name"] == "Calidad"
    assert item["params"] == {"min_fscore": 7, "min_margin_of_safety": "0.25", "require_positive_fcf": True}


def test_la_fecha_no_se_guarda(ana):
    assert save(ana, min_fscore=7, as_of="2026-01-01").json()["params"] == {"min_fscore": 7}


def test_el_mismo_nombre_reemplaza_sin_duplicar(ana):
    save(ana, "Calidad", min_fscore=7)
    r = save(ana, "calidad", min_fscore=5)
    assert r.status_code == 200 and SavedScreen.objects.count() == 1
    assert ana.get(URL).json()[0]["params"] == {"min_fscore": 5}


@pytest.mark.parametrize(
    "body",
    [
        {"name": "", "params": {"min_fscore": 7}},
        {"name": "x" * 61, "params": {"min_fscore": 7}},
        {"name": 5, "params": {"min_fscore": 7}},
        {"name": "Vacío", "params": {}},
        {"name": "Malo", "params": {"min_fscore": "siete"}},
        {"name": "Malo", "params": {"max_debt_to_assets": "NaN"}},
        {"name": "Malo", "params": [1]},
        {"name": "Malo"},
    ],
)
def test_lo_invalido_se_rechaza_sin_guardar(ana, body):
    assert ana.post(URL, body, format="json").status_code == 400
    assert not SavedScreen.objects.exists()


def test_cada_usuario_ve_y_borra_solo_lo_suyo(ana):
    pk = save(ana, min_fscore=7).json()["id"]
    beto = client_for("beto")
    assert beto.get(URL).json() == []
    assert beto.delete(f"{URL}/{pk}").status_code == 404
    assert ana.delete(f"{URL}/{pk}").status_code == 204 and ana.get(URL).json() == []


def test_hay_un_maximo_pero_se_puede_reemplazar(ana):
    for i in range(MAX_SAVED):
        assert save(ana, f"F{i}", min_fscore=1).status_code == 201
    assert save(ana, "Otro", min_fscore=1).status_code == 400
    assert save(ana, "F0", min_fscore=2).status_code == 200


def test_exige_sesion(db):
    assert APIClient().get(URL).status_code in (401, 403)
