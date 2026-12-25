"""Quant Lab por MCP: solo lo del dueño de la credencial, con su permiso, sin entrenar nada y sin puntajes por emisora."""

import json

import pytest
from django.contrib.auth import get_user_model

from modules.accounts.models import InvestmentAccount
from modules.quant.features import FEATURES
from modules.quant.models import QuantExperiment
from modules.quant.services import create_experiment
from modules.quant.test_api import sembrar

from . import quant_tools
from .models import McpAuditLog
from .services import McpError, McpPermissionError, create_credential, run_tool


def _owner(name):
    user = get_user_model().objects.create_user(name, password="x")
    return user, InvestmentAccount.objects.create(owner=user, name="GBM", broker="GBM_USA")


@pytest.fixture
def lab(db):
    user, account = _owner("ana")
    sembrar()
    exp = create_experiment(
        user, "Primero", {"horizon": 20, "models": ["reversal_5", "random", "ridge"], "seed": 3}
    )
    cred, key = create_credential(user, "q", ["quant:read"], [account])
    return user, account, exp, cred, key


def test_resumen_describe_cada_factor_y_el_costo_de_otro_intento(lab):
    _, _, _, cred, _ = lab
    o = quant_tools.quant_lab_overview(cred)
    assert [f["id"] for f in o["factors"]] == FEATURES and all(f["description"] for f in o["factors"])
    assert o["universe"]["size"] == 22 and "T0" in o["universe"]["tickers"]
    by_horizon = {h["sessions"]: h for h in o["horizons"]}
    assert (by_horizon[5]["trials_in_window"], by_horizon[20]["trials_in_window"]) == (0, 1)
    # Bonferroni bilateral al 5 % con dos intentos: 2.241; con uno manda el mínimo de 2
    assert by_horizon[20]["required_t_next_trial"] == 2.241 and by_horizon[5]["required_t_next_trial"] == 2.0
    assert "no es una recomendación" in o["disclaimer"]


def test_el_detalle_trae_las_metricas_guardadas_sin_curvas_ni_puntajes(lab):
    _, _, exp, cred, _ = lab
    d = quant_tools.get_quant_experiment(cred, exp.id)
    stored = exp.result["models"]["ridge"]
    for part in ("test", "valid"):
        assert d["models"]["ridge"][part]["rank_ic"] == pytest.approx(stored[part]["rank_ic"], abs=1e-6)
    backtest = d["models"]["ridge"]["backtest"]
    for name, block in (("strategy", backtest), ("benchmark_equal_weight", d["benchmarks"])):
        saved = stored["backtest"][name]["total_return"]
        assert block[name]["total_return"] == pytest.approx(saved, abs=1e-6)
    assert "benchmark_equal_weight" not in backtest  # igual en todos los modelos: va una sola vez
    assert (
        d["promotion"]["reasons"] == exp.result["promotion"]["reasons"]
        and d["result_hash"] == exp.result_hash
    )
    assert len(d["universe"]) == 22 and "T0" in d["universe"] and "instrument_ids" not in d["config"]
    raw = json.dumps(d)
    assert 'equity"' not in raw and "latest_scores" not in raw and len(raw) < 15_000


def test_un_modelo_no_disponible_o_un_backtest_fallido_no_rompen_el_detalle(lab):
    user, _, exp, cred, _ = lab
    result = json.loads(json.dumps(exp.result))
    result["models"]["lightgbm"] = {
        "label": "LightGBM",
        "kind": "learned",
        "unavailable": "Falta el entorno.",
    }
    result["models"]["ridge"]["backtest"] = {"error": "Sin fechas."}
    del result["meta"]["tickers"]
    other = QuantExperiment.objects.create(
        user=user, name="x", horizon=20, config=exp.config, dataset_hash="a", result_hash="b", quant_version="1",
        candidate="ridge", verdict="NO_PROMOVIDO", result=result,
    )  # fmt: skip
    d = quant_tools.get_quant_experiment(cred, other.id)
    assert d["models"]["lightgbm"]["unavailable"] and d["models"]["ridge"]["backtest"] == {
        "error": "Sin fechas."
    }
    assert d["universe"][0] == str(exp.result["meta"]["universe"][0])


def test_los_experimentos_de_otra_persona_no_existen(lab):
    _, _, exp, cred, _ = lab
    other, account = _owner("beto")
    foreign, _ = create_credential(other, "q", ["quant:read"], [account])
    listing = quant_tools.list_quant_experiments(foreign)
    assert listing["experiments"] == [] and listing["total"] == 0
    assert quant_tools.quant_lab_overview(foreign)["horizons"][1]["trials_in_window"] == 0
    with pytest.raises(McpError, match="no encontrado"):
        quant_tools.get_quant_experiment(foreign, exp.id)
    assert [e["id"] for e in quant_tools.list_quant_experiments(cred)["experiments"]] == [exp.id]


def test_entradas_invalidas_son_error_controlado(lab):
    _, _, _, cred, _ = lab
    for bad in (0, -1, 51, True, "5", 1.5, None):
        with pytest.raises(McpError, match="limit"):
            quant_tools.list_quant_experiments(cred, bad)
    for bad in (0, -1, 2**63, True, "1", None):
        with pytest.raises(McpError, match="experiment_id"):
            quant_tools.get_quant_experiment(cred, bad)
    with pytest.raises(McpError, match="no encontrado"):
        quant_tools.get_quant_experiment(cred, 2**63 - 1)


def test_exige_su_permiso_se_audita_y_no_crea_intentos(lab):
    user, account, exp, _, key = lab
    _, research = create_credential(user, "r", ["research:read", "portfolio:read"], [account])
    for name, params in (
        ("quant_lab_overview", {}),
        ("list_quant_experiments", {"limit": 5}),
        ("get_quant_experiment", {"experiment_id": exp.id}),
    ):
        fn = getattr(quant_tools, name)
        with pytest.raises(McpPermissionError, match="quant:read"):
            run_tool(research, name, "quant:read", fn, params)
        assert run_tool(key, name, "quant:read", fn, params)["disclaimer"]
        assert set(McpAuditLog.objects.filter(tool=name).values_list("status", flat=True)) == {"ok", "denied"}
    assert QuantExperiment.objects.count() == 1


def test_sin_universo_ni_experimentos_responde_vacio(db):
    user, account = _owner("ana")
    cred, _ = create_credential(user, "q", ["quant:read"], [account])
    o = quant_tools.quant_lab_overview(cred)
    assert (o["universe"]["size"], o["universe"]["last_bar"]) == (0, None)
    assert quant_tools.list_quant_experiments(cred)["experiments"] == []
