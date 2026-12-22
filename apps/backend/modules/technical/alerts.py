"""Evaluación de alertas. Idempotente: una alerta disparada no se vuelve a evaluar."""

from django.utils import timezone

from .api import _bars_for
from .models import PriceAlert
from .quotes import latest_quote
from .signals import SignalError, analyze
from .split_view import split_ratio, unexplained_jump

MAX_ACTIVE_PER_USER = 100
SIGNAL_IDS = {
    "breakout",
    "reclaim_ma",
    "oversold",
    "oversold_bounce",
    "trend_up",
    "macd_bull_cross",
    "volume_spike",
    "near_level",
}


def _text(value) -> str:
    return format(round(value, 6).normalize(), "f")


def _bars(instrument_id):
    return _bars_for(instrument_id, 300)[0]


def current_threshold(alert: PriceAlert, until=None):
    """(umbral en la base de precio actual, proporción del split). El umbral guardado no se modifica."""
    created = timezone.localtime(alert.created_at).date()
    ratio = split_ratio(alert.instrument_id, created, until or timezone.localdate())
    return alert.threshold / ratio, ratio


def _check(alert: PriceAlert) -> dict | None:
    """Devuelve el detalle del disparo o None si todavía no se cumple (o no se puede evaluar)."""
    now = timezone.now()
    if alert.kind in (PriceAlert.Kind.PRICE_ABOVE, PriceAlert.Kind.PRICE_BELOW):
        mp = latest_quote(alert.instrument)
        if mp is None:
            return None
        threshold, ratio = current_threshold(alert, mp.day)
        hit = mp.price >= threshold if alert.kind == PriceAlert.Kind.PRICE_ABOVE else mp.price <= threshold
        if not hit:
            return None
        age = round((now - mp.observed_at).total_seconds() / 3600, 1)
        extra = {}
        if ratio != 1:
            extra = {"split_ratio": _text(ratio), "original_threshold": _text(alert.threshold)}
        elif last := unexplained_jump(alert.instrument_id, mp.price, mp.kind):
            # Se dispara igual: callarla sería peor si la caída es real.
            extra = {"possible_split_since": last.isoformat()}
        return {"price": format(mp.price.normalize(), "f"), "provider": mp.provider, "observed_at": mp.observed_at.isoformat(),
                "age_hours": age, "threshold": _text(threshold), "stale": age > 72, **extra}  # fmt: skip
    bars = _bars(alert.instrument_id)
    if len(bars) < 2:
        return None
    try:
        res = analyze(bars)
    except SignalError:
        return None
    sig = next((s for s in res["signals"] if s["id"] == alert.signal_id), None)
    if sig is None or sig["fired"] is not True:
        return None
    return {
        "signal": alert.signal_id,
        "rule": sig["rule"],
        "as_of": str(res["as_of"]),
        "conditions": sig["conditions"],
    }


def evaluate(alerts) -> list[PriceAlert]:
    """Evalúa las alertas activas dadas y marca las que se cumplen. Devuelve las disparadas."""
    fired = []
    for a in alerts:
        if not a.active or a.triggered_at is not None:
            continue
        detail = _check(a)
        if detail is None:
            continue
        a.triggered_at, a.triggered_detail, a.active = timezone.now(), detail, False
        a.save(update_fields=["triggered_at", "triggered_detail", "active"])
        fired.append(a)
    return fired


def describe(alert: PriceAlert) -> tuple[str, str]:
    """(título, texto) de una alerta disparada, para un aviso corto. Declara si el precio es viejo."""
    ident = alert.instrument.identifiers.filter(kind="TICKER").first()
    name = ident.value if ident else alert.instrument.name
    d = alert.triggered_detail
    if alert.kind == PriceAlert.Kind.SIGNAL:
        title, text = f"{name}: señal técnica", f"{d['rule']} (datos al {d['as_of']})"
    else:
        side = "sobre" if alert.kind == PriceAlert.Kind.PRICE_ABOVE else "bajo"
        title = f"{name} en {d['price']}"
        text = f"Está {side} tu alerta de {d['threshold']}. Precio de hace {d['age_hours']:.0f} h ({d['provider']})."
        if "split_ratio" in d:
            text += f" Umbral ajustado por un split (antes {d['original_threshold']})."
        if "possible_split_since" in d:
            text += f" Difiere mucho del cierre del {d['possible_split_since']}: revisa si hubo un split."
        if d["stale"]:
            text = "DATO VIEJO. " + text
    if alert.note:
        text += f" Nota: {alert.note}"
    return tuple(" ".join(part.split()) for part in (title, text))  # sin tabuladores ni saltos
