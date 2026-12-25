"""Quant Lab por MCP: consulta de factores, criterios y experimentos ya guardados. Solo lectura.

No entrena ni verifica experimentos: cada intento endurece la corrección por pruebas múltiples, así que lanzarlos es
decisión del usuario, desde Quant Lab. Tampoco entrega los puntajes por emisora, que podrían leerse como
recomendaciones."""

from dataclasses import asdict

from modules.quant.features import FEATURES
from modules.quant.models import QuantExperiment, QuantUniverseMember
from modules.quant.promotion import Criteria, required_t
from modules.quant.runner import ALL_MODELS, DEFAULT_FOLDS, HORIZONS, LEARNED, MODEL_LABELS
from modules.quant.services import MIN_BARS, TRIALS_WINDOW_DAYS, prior_trials, series_summary
from modules.valuations.fair_value import plain

from .services import McpError

MAX_EXPERIMENTS = 50
MAX_ID = 2**63 - 1
DISCLAIMER = (
    "Investigación con datos pasados; no es una recomendación de inversión ni autoriza operar. El universo son "
    "empresas grandes de hoy (sesgo de supervivencia). Proponer ideas después de ver los resultados de prueba también "
    "sesga: cada idea debe probarse como un experimento nuevo en Quant Lab, donde cuenta como intento."
)
FEATURE_INFO = {
    "ret_5": "Rendimiento de 5 sesiones",
    "ret_20": "Rendimiento de 20 sesiones",
    "ret_60": "Rendimiento de 60 sesiones",
    "vol_20": "Volatilidad diaria de 20 sesiones",
    "dist_sma_20": "Distancia del cierre a su media de 20 sesiones",
    "dist_sma_50": "Distancia del cierre a su media de 50 sesiones",
    "dd_60": "Caída desde el máximo de 60 sesiones",
    "rsi_14": "RSI de 14 sesiones, entre 0 y 1",
}


def _whole(value, name: str, lo: int, hi: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not lo <= value <= hi:
        raise McpError(f"{name} debe ser un entero entre {lo} y {hi}.")
    return value


def quant_lab_overview(cred) -> dict:
    """Con qué trabaja el laboratorio y cuánto costaría, en exigencia estadística, un intento más."""
    universe = series_summary(list(QuantUniverseMember.objects.values_list("instrument_id", flat=True)))
    criteria = Criteria()
    trials = {h: prior_trials(cred.owner, h) for h in HORIZONS}
    return plain(
        {
            "factors": [{"id": f, "description": FEATURE_INFO[f]} for f in FEATURES],
            "models": [
                {"id": m, "label": MODEL_LABELS[m], "kind": "learned" if m in LEARNED else "baseline"}
                for m in ALL_MODELS
            ],
            "universe": {
                "size": len(universe),
                "tickers": sorted(row["ticker"] for row in universe),
                "min_bars": MIN_BARS,
                "last_bar": max((row["last"] for row in universe), default=None),
            },
            "default_folds": DEFAULT_FOLDS,
            "promotion_criteria": asdict(criteria),
            "trials_window_days": TRIALS_WINDOW_DAYS,
            "horizons": [
                {
                    "sessions": h,
                    "trials_in_window": n,
                    "required_t_next_trial": round(required_t(criteria.min_t_adjusted, n + 1), 3),
                }
                for h, n in trials.items()
            ],
            "disclaimer": DISCLAIMER,
        }
    )


def _summary(e: QuantExperiment) -> dict:
    candidate = e.result["models"][e.candidate]
    return {
        "id": e.id,
        "name": e.name,
        "created_at": e.created_at,
        "horizon": e.horizon,
        "verdict": e.verdict,
        "candidate": e.candidate,
        "candidate_label": candidate["label"],
        "test_rank_ic": candidate["test"]["rank_ic"]["mean"],
        "trials": e.trials,
        "universe_size": len(e.result["meta"]["universe"]),
        "dataset_hash": e.dataset_hash,
    }


def list_quant_experiments(cred, limit: int = 20) -> dict:
    limit = _whole(limit, "limit", 1, MAX_EXPERIMENTS)
    mine = QuantExperiment.objects.filter(user=cred.owner)
    return plain(
        {
            "experiments": [_summary(e) for e in mine[:limit]],
            "total": mine.count(),
            "disclaimer": DISCLAIMER,
        }
    )


def _rounded(obj):
    """Seis decimales bastan para interpretar y reducen a la mitad lo que lee el cliente; lo guardado no cambia."""
    if isinstance(obj, float):
        return round(obj, 6)
    if isinstance(obj, dict):
        return {k: _rounded(v) for k, v in obj.items()}
    return [_rounded(v) for v in obj] if isinstance(obj, list) else obj


def _curve_free(block):
    """El resumen de una curva de capital sin sus cientos de puntos diarios."""
    return {k: v for k, v in block.items() if k != "equity"} if isinstance(block, dict) else block


def _model(model: dict, benchmarks: dict) -> dict:
    """Sin curvas ni configuración repetida; las referencias iguales a las comunes no se repiten en cada modelo."""
    out = {k: v for k, v in model.items() if k != "backtest"}
    if backtest := model.get("backtest"):
        kept = {k: _curve_free(v) for k, v in backtest.items() if k not in ("config", "dates")}
        out["backtest"] = {k: v for k, v in kept.items() if k not in benchmarks or v != benchmarks[k]}
    return out


def get_quant_experiment(cred, experiment_id: int) -> dict:
    experiment_id = _whole(experiment_id, "experiment_id", 1, MAX_ID)
    e = QuantExperiment.objects.filter(user=cred.owner, pk=experiment_id).first()
    if e is None:
        raise McpError("Experimento no encontrado.")
    meta = e.result["meta"]
    names = meta.get("tickers", {})
    reference = e.result["models"][e.candidate].get("backtest", {})
    benchmarks = {k: _curve_free(v) for k, v in reference.items() if k.startswith("benchmark_")}
    detail = plain(
        {
            **_summary(e),
            "quant_version": e.quant_version,
            "result_hash": e.result_hash,
            "config": {k: v for k, v in e.config.items() if k != "instrument_ids"},
            "universe": [names.get(str(i), str(i)) for i in meta["universe"]],
            "factors": meta["features"],
            "split": meta["split"],
            "return_basis": meta.get("return_basis"),
            "caveats": meta.get("caveats", []),
            "benchmarks": benchmarks,
            "models": {name: _model(model, benchmarks) for name, model in e.result["models"].items()},
            "best_baseline": e.result.get("best_baseline"),
            "promotion": e.result["promotion"],
            "omitted": "Curvas diarias de capital y puntajes por emisora: se ven en Quant Lab.",
            "disclaimer": DISCLAIMER,
        }
    )
    return _rounded(detail)
