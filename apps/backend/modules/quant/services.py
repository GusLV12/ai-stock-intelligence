"""Carga de datos desde la base y ciclo de vida de los experimentos (crear y verificar reproducibilidad)."""

from collections import defaultdict
from datetime import date, timedelta

from django.db.models import Count, Max, Min
from django.utils import timezone

from modules.instruments.models import InstrumentIdentifier
from modules.pricing.history_models import DailyClose

from .features import MIN_HISTORY
from .models import QuantExperiment, QuantUniverseMember
from .runner import QUANT_VERSION, run_experiment

MIN_BARS = MIN_HISTORY + 10
TRIALS_WINDOW_DAYS = 365


def _ohlc(r, adjusted: bool) -> dict:
    """open/high/low escalados con el mismo factor de ajuste que el cierre, para que las velas sean coherentes."""
    k = float(r.adj_close / r.close) if adjusted else 1.0
    return {f: (None if getattr(r, f) is None else float(getattr(r, f)) * k) for f in ("open", "high", "low")}


def load_series(as_of: date | None = None, instrument_ids: list[int] | None = None) -> tuple[dict, dict]:
    """Velas por instrumento (proveedor con más datos, para no mezclar ajustes distintos), hasta `as_of`.
    `close` es el cierre ajustado por dividendos cuando el instrumento lo tiene completo (retorno total).
    Devuelve (series, tickers). Solo instrumentos con historial suficiente."""
    if instrument_ids is None:
        instrument_ids = QuantUniverseMember.objects.values_list("instrument_id", flat=True)
    qs = DailyClose.objects.filter(instrument_id__in=instrument_ids).order_by("instrument_id", "date")
    if as_of is not None:
        qs = qs.filter(date__lte=as_of)
    by_inst: dict = defaultdict(lambda: defaultdict(list))
    for r in qs:
        by_inst[r.instrument_id][r.provider].append(r)
    series = {}
    for inst, providers in by_inst.items():
        rows = providers[max(providers, key=lambda p: len(providers[p]))]
        if len(rows) >= MIN_BARS:
            # Retorno total: si TODAS las barras tienen cierre ajustado por dividendos se usa ese; si falta alguna se
            # usa el cierre real de todo el instrumento (no se mezclan bases) y se declara en el resultado.
            adjusted = all(r.adj_close is not None for r in rows)
            series[inst] = [
                {
                    "date": r.date,
                    "close": float(r.adj_close if adjusted else r.close),
                    "raw_close": float(r.close),
                    "volume": r.volume,
                    "adjusted": adjusted,
                    **_ohlc(r, adjusted),
                }
                for r in rows
            ]
    tickers = dict(
        InstrumentIdentifier.objects.filter(kind="TICKER", instrument_id__in=list(series)).values_list(
            "instrument_id", "value"
        )
    )
    return series, tickers


def series_summary(instrument_ids: list[int]) -> list[dict]:
    """Velas y última fecha de cada instrumento que usaría `load_series`, sin cargar las velas."""
    best: dict = {}
    rows = (
        DailyClose.objects.filter(instrument_id__in=instrument_ids)
        .values("instrument_id", "provider")
        .annotate(bars=Count("id"), first=Min("date"), last=Max("date"))
        .order_by("instrument_id", "first")
    )
    for r in rows:  # como load_series: el proveedor con más velas; en empate, el que empieza antes
        if r["instrument_id"] not in best or r["bars"] > best[r["instrument_id"]]["bars"]:
            best[r["instrument_id"]] = r
    chosen = [r for r in best.values() if r["bars"] >= MIN_BARS]
    tickers = dict(
        InstrumentIdentifier.objects.filter(
            kind="TICKER", instrument_id__in=[r["instrument_id"] for r in chosen]
        ).values_list("instrument_id", "value")
    )
    return [
        {
            "instrument": r["instrument_id"],
            "ticker": tickers.get(r["instrument_id"], str(r["instrument_id"])),
            "bars": r["bars"],
            "last": r["last"],
        }
        for r in chosen
    ]


def prior_trials(user, horizon: int) -> int:
    """Intentos del último año con ese horizonte. Los datos de un día y del siguiente se solapan casi por completo:
    contar solo los idénticos dejaría reiniciar la corrección con cada cierre nuevo."""
    since = timezone.now() - timedelta(days=TRIALS_WINDOW_DAYS)
    return QuantExperiment.objects.filter(user=user, horizon=horizon, created_at__gte=since).count()


def create_experiment(user, name: str, config: dict) -> QuantExperiment:
    instrument_ids = config.get("instrument_ids")
    if instrument_ids is None:
        instrument_ids = list(QuantUniverseMember.objects.values_list("instrument_id", flat=True))
    series, tickers = load_series(instrument_ids=instrument_ids)
    if not series:
        raise ValueError(
            f"Ningún instrumento tiene historial suficiente (≥ {MIN_BARS} cierres). Carga emisoras desde el buscador de Técnico y habilítalas en Quant Lab."
        )
    as_of = max(b["date"] for bars in series.values() for b in bars)
    cfg = {**config, "as_of": as_of.isoformat(), "instrument_ids": sorted(series)}
    prior = prior_trials(user, int(cfg.get("horizon", 20)))
    result = run_experiment(series, cfg, trials=prior + 1)
    result["meta"]["tickers"] = {str(i): tickers.get(i, str(i)) for i in series}
    return QuantExperiment.objects.create(
        user=user, name=name, horizon=result["meta"]["horizon"], config=cfg, dataset_hash=result["meta"]["dataset_hash"],
        result_hash=result["result_hash"], quant_version=QUANT_VERSION, candidate=result["candidate"],
        verdict=result["promotion"]["verdict"], trials=prior + 1, result=result,
    )  # fmt: skip


def verify(exp: QuantExperiment) -> dict:
    """Vuelve a correr el experimento con los mismos datos (hasta su `as_of`), configuración y semilla, y compara huellas."""
    cfg = exp.config
    series, _ = load_series(date.fromisoformat(cfg["as_of"]), cfg["instrument_ids"])
    if not series:
        return {"reproducible": False, "reason": "Ya no hay datos para esos instrumentos y fecha."}
    new = run_experiment(series, cfg, trials=exp.trials)
    same_data = new["meta"]["dataset_hash"] == exp.dataset_hash
    ok = same_data and new["result_hash"] == exp.result_hash
    return {
        "reproducible": ok, "dataset_hash_equal": same_data, "stored_result_hash": exp.result_hash, "new_result_hash": new["result_hash"],
        "reason": "Mismo resultado." if ok else ("Los datos históricos guardados cambiaron (el proveedor corrigió o se borraron cierres)." if not same_data else "Mismo dato, distinto resultado: revisar versiones de librerías."),
    }  # fmt: skip
