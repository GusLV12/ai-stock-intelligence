"""Screener de acciones potencialmente infravaloradas (plan 6).

Prioriza empresas para ESTUDIO mediante filtros cuantitativos; NO produce recomendaciones de compra.
Reglas: un dato faltante nunca aprueba ni suma cero: el filtro queda «sin dato» y la empresa se excluye
con el motivo. El ASI Rating son dimensiones visibles, sin puntaje agregado (se diseñará tras validarlo con
datos históricos). Cada resultado conserva de dónde salió cada dato para poder reproducirlo.
"""

from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from django.utils import timezone

from modules.instruments.known import ABROAD, PEER_GROUPS, country_of, industry_of
from modules.instruments.models import Instrument, InstrumentIdentifier
from modules.pricing.history_models import DailyClose
from modules.technical.models import TechnicalClose
from modules.technical.quotes import latest_quote
from modules.technical.split_view import split_ratio
from modules.valuations.fair_value import plain
from modules.valuations.models import Valuation

from . import piotroski
from .multiples import fx_to, measure
from .quality import measures
from .services import latest_years

# v2: precio, tamaño, liquidez, giro, país, ROIC y dilución. v3: margen y crecimiento de utilidad por acción y de flujo libre
MODEL_VERSION = "screener-v3"
STALE_MONTHS = 15
STALE_PRICE_DAYS = 7
VOLUME_DAYS = 20  # sesiones con las que se promedia lo negociado al día
MIN_VOLUME_DAYS = 18
COUNTRIES = tuple(sorted({"Estados Unidos", *ABROAD.values()}))
HUGE = Decimal(10) ** 15
KEY_FIELDS = ["revenue", "gross_profit", "net_income", "cfo", "total_assets", "current_assets",
              "current_liabilities", "long_term_debt", "shares_outstanding"]  # fmt: skip
CONSENSUS_NOTE = (
    "Consenso de analistas deshabilitado: no hay un proveedor con licencia conectado. "
    "Los objetivos publicados por terceros pueden requerir licencia de datos."
)


class ScreenError(ValueError):
    """Parámetros inválidos; el mensaje se muestra tal cual."""


def _dec(params: dict, key: str, low=None, high=None):
    v = params.get(key)
    if v is None or v == "":
        return None
    try:
        d = Decimal(str(v))
    except InvalidOperation:
        raise ScreenError(f"{key}: número inválido ({v!r}).") from None
    if not d.is_finite() or (low is not None and d < low) or (high is not None and d > high):
        raise ScreenError(f"{key}: fuera de rango.")
    return d


def _choice(params: dict, key: str, allowed) -> str | None:
    v = params.get(key)
    if v is None or v == "":
        return None
    if not isinstance(v, str) or v not in allowed:
        raise ScreenError(f"{key}: opción desconocida.")
    return v


def _flag(params: dict, key: str) -> bool:
    v = params.get(key)
    if v is None or isinstance(v, bool):
        return bool(v)
    raise ScreenError(f"{key}: usa true o false.")


def parse_params(params: dict) -> dict:
    if not isinstance(params, dict):
        raise ScreenError("Envía los filtros como objeto JSON.")
    fscore = params.get("min_fscore")
    if fscore is not None:
        if isinstance(fscore, bool) or str(fscore).strip() not in {str(n) for n in range(10)}:
            raise ScreenError("El F-Score mínimo debe ser un número entero de 0 a 9.")
        fscore = int(fscore)
    as_of = params.get("as_of")
    if as_of:
        try:
            as_of = date.fromisoformat(str(as_of))
        except ValueError:
            raise ScreenError("as_of: fecha ISO (AAAA-MM-DD).") from None
        if as_of > timezone.localdate():
            raise ScreenError("La fecha de los datos no puede ser futura.")
    return {
        "min_fscore": fscore,
        "allow_partial_fscore": _flag(params, "allow_partial_fscore"),
        "min_margin_of_safety": _dec(params, "min_margin_of_safety", Decimal(-1), Decimal(1)),
        "require_positive_fcf": _flag(params, "require_positive_fcf"),
        "max_debt_to_assets": _dec(params, "max_debt_to_assets", Decimal(0), Decimal(5)),
        "min_revenue_growth": _dec(params, "min_revenue_growth", Decimal(-1), Decimal(20)),
        "max_pe": _dec(params, "max_pe", Decimal(0), Decimal(10_000)),
        "min_roic": _dec(params, "min_roic", Decimal(-1), Decimal(20)),
        "max_dilution": _dec(params, "max_dilution", Decimal(-1), Decimal(20)),
        "min_operating_margin": _dec(params, "min_operating_margin", Decimal(-1), Decimal(1)),
        "min_eps_growth": _dec(params, "min_eps_growth", Decimal(-1), Decimal(20)),
        "min_fcf_growth": _dec(params, "min_fcf_growth", Decimal(-1), Decimal(20)),
        "min_market_cap": _dec(params, "min_market_cap", Decimal(0), HUGE),
        "min_dollar_volume": _dec(params, "min_dollar_volume", Decimal(0), HUGE),
        "sector": _choice(params, "sector", PEER_GROUPS),
        "country": _choice(params, "country", COUNTRIES),
        "require_fresh_data": _flag(params, "require_fresh_data"),
        "as_of": as_of or None,
    }


def _months_between(a: date, b: date) -> Decimal:
    return Decimal((b - a).days) / Decimal("30.4")


def _ratio(n, d):
    return None if n is None or d in (None, 0) else Decimal(n) / Decimal(d)


def _as_dict(fy) -> dict:
    return {f: getattr(fy, f) for f in ["net_income", "cfo", "total_assets", "long_term_debt", "current_assets",
            "current_liabilities", "shares_outstanding", "gross_profit", "revenue"]}  # fmt: skip


def _price_for(instrument, as_of: date | None):
    """(precio, proveedor, momento, moneda). Con `as_of`, solo lo observado hasta esa fecha: nunca un precio posterior."""
    quote = latest_quote(instrument, as_of)
    return (
        (quote.price, quote.provider, quote.close_date or quote.observed_at, quote.currency)
        if quote
        else None
    )


def dollar_volume(instrument, until: date) -> Decimal | None:
    """Promedio negociado al día, en USD, en las últimas 20 sesiones guardadas hasta `until`. None si faltan o son viejas."""
    if instrument.currency != "USD":
        return None
    found = []
    for model in (DailyClose, TechnicalClose):
        rows = list(
            model.objects.filter(instrument=instrument, date__lte=until)
            .order_by("-date")
            .values_list("date", "close", "volume")[:VOLUME_DAYS]
        )
        if len(rows) == VOLUME_DAYS:
            found.append(rows)
    rows = max(found, key=lambda r: r[0][0], default=None)
    if rows is None or (until - rows[0][0]).days > STALE_PRICE_DAYS:
        return None
    traded = [close * volume for _, close, volume in rows if volume and volume > 0]
    return sum(traded) / len(traded) if len(traded) >= MIN_VOLUME_DAYS else None


def _day(moment) -> date:
    return timezone.localtime(moment).date() if isinstance(moment, datetime) else moment


def _valuation_for(user, instrument, price, as_of: date | None, price_day: date | None = None):
    """Última valoración del usuario (hasta `as_of`, si se indica); el margen se recalcula con el precio dado.
    Si hubo un split entre la valoración y ese precio, el valor por acción se lleva a la base del precio."""
    qs = Valuation.objects.filter(user=user, instrument=instrument)
    if as_of:
        qs = qs.filter(created_at__date__lte=as_of)
    v = qs.order_by("-created_at", "-id").first()
    if v is None:
        return None
    central = v.output.get("central_value")
    if central is None:
        return {
            "id": v.id,
            "central_value": None,
            "margin_of_safety": None,
            "note": "La valoración no dio valor central.",
        }
    central = Decimal(central)
    if price_day:
        central /= split_ratio(instrument.id, _day(v.created_at), price_day)
    margin = None if price is None or central <= 0 else (central - price) / central
    return {
        "id": v.id,
        "central_value": central,
        "margin_of_safety": margin,
        "created_at": v.created_at,
        "note": None,
    }


def _rating(label, basis):
    return {"label": label, "basis": basis}


def _ratings(fscore, margin, growth, debt_ratio, current_ratio, coverage, fin_months, price_age_days):
    if margin is None:
        valuation = _rating("No evaluable", "Sin valoración guardada o sin precio.")
    elif margin >= Decimal("0.25"):
        valuation = _rating("Atractiva", f"Margen de seguridad {margin:.1%}.")
    elif margin >= 0:
        valuation = _rating("Neutral", f"Margen de seguridad {margin:.1%}.")
    else:
        valuation = _rating("Cara", f"El precio supera el valor estimado ({margin:.1%}).")

    if fscore["status"] == "no_aplica":
        quality = _rating("No aplica", fscore["note"])
    elif fscore["evaluable_criteria"] < 6:
        quality = _rating("No evaluable", f"Solo {fscore['evaluable_criteria']} de 9 criterios evaluables.")
    else:
        s = fscore["score"]
        quality = _rating(
            "Alta" if s >= 7 else ("Media" if s >= 4 else "Baja"),
            f"F-Score {s}/{fscore['evaluable_criteria']}.",
        )

    if growth is None:
        grow = _rating("No evaluable", "Sin dos años consecutivos de ventas en la misma moneda.")
    else:
        grow = _rating(
            "Alto" if growth > Decimal("0.10") else ("Moderado" if growth >= 0 else "Negativo"),
            f"Ventas {growth:+.1%} anual.",
        )

    if debt_ratio is None and current_ratio is None:
        risk = _rating("No evaluable", "Sin datos de deuda ni de liquidez.")
    elif (debt_ratio is not None and debt_ratio > Decimal("0.6")) or (
        current_ratio is not None and current_ratio < 1
    ):
        risk = _rating("Alto", "Deuda/activos > 60% o razón corriente < 1.")
    elif debt_ratio is not None and debt_ratio > Decimal("0.4"):
        risk = _rating("Medio", "Deuda/activos entre 40% y 60%.")
    elif debt_ratio is None or current_ratio is None:  # «bajo» exige conocer las dos cosas
        risk = _rating("No evaluable", "Falta el dato de deuda o el de liquidez.")
    else:
        risk = _rating("Bajo", "Deuda y liquidez dentro de rangos holgados.")

    fresh = fin_months is not None and fin_months <= STALE_MONTHS
    price_ok = price_age_days is not None and price_age_days <= STALE_PRICE_DAYS
    if coverage >= Decimal("0.8") and fresh and price_ok:
        dq = _rating("Buena", "Cobertura alta, estados vigentes y precio reciente.")
    elif coverage >= Decimal("0.5"):
        dq = _rating("Parcial", "Faltan datos o están desactualizados.")
    else:
        dq = _rating("Pobre", "Cobertura baja de datos.")
    return {
        "valuation": valuation,
        "financial_quality": quality,
        "growth": grow,
        "risk": risk,
        "data_quality": dq,
    }


def _check(name, passed, detail):
    return {"filter": name, "passed": passed, "detail": detail}


def _limit(name, value, limit, text, missing, at_most=False):
    passed = None if value is None else (value <= limit if at_most else value >= limit)
    return _check(name, passed, missing if value is None else text)


def _same(name, value, wanted):
    return _check(name, None if value is None else value == wanted, value or "La app no lo tiene registrado.")


def _business(instrument, ticker, years, quote, f, today) -> dict:
    """Lo que no depende de una valoración del usuario: precio, tamaño, liquidez, giro, país y calidad."""
    cur, prev = years[0], (years[1] if len(years) > 1 else None)
    out = {"pe": None, "market_cap": None}
    if quote:
        # Con una fecha pasada no se usa el tipo de cambio de hoy.
        past = f["as_of"] is not None and f["as_of"] < date.today()
        fx = None if past and cur.currency != quote[3] else fx_to(cur.currency, quote[3])
        found = measure(instrument, years, quote[0], _day(quote[2]), fx)
        out = {"pe": found["pe"], "market_cap": found["market_cap"] if quote[3] == "USD" else None}
    sector = industry_of(ticker, instrument.asset_class)
    quality = measures(cur, prev, instrument.sector_kind == "bank")
    return {
        **out,
        "loss": cur.net_income is not None and cur.net_income <= 0,
        "roic": quality["roic"],
        **{k: quality[k] for k in ("dilution", "operating_margin", "eps_growth", "fcf_growth")},
        "dollar_volume": dollar_volume(instrument, today),
        "sector": sector if sector in PEER_GROUPS else None,
        "country": country_of(ticker),
    }


def _business_checks(b: dict, f: dict) -> list[dict]:
    checks = []
    if f["max_pe"] is not None:
        if b["loss"]:  # se sabe que pierde: no es un dato que falte
            checks.append(_check("max_pe", False, "Perdió dinero: no tiene P/E."))
        else:
            checks.append(_limit("max_pe", b["pe"], f["max_pe"], f"P/E {b['pe']}.", "Sin P/E.", at_most=True))
    percent = {
        k: "" if b[k] is None else f"{b[k]:+.1%}"
        for k in ("roic", "dilution", "operating_margin", "eps_growth", "fcf_growth")
    }
    if f["min_roic"] is not None:
        checks.append(_limit("min_roic", b["roic"], f["min_roic"], f"ROIC {percent['roic']}.", "Sin ROIC."))
    if f["max_dilution"] is not None:
        checks.append(_limit("max_dilution", b["dilution"], f["max_dilution"], f"Acciones {percent['dilution']}.",
                             "Sin las acciones de dos años seguidos.", at_most=True))  # fmt: skip
    no_growth = "Sin dos años seguidos, o el anterior no fue positivo."
    for key, text, missing in (
        ("operating_margin", "Margen de operación", "Sin utilidad de operación o ventas."),
        ("eps_growth", "Utilidad por acción", no_growth),
        ("fcf_growth", "Flujo libre", no_growth),
    ):
        if (floor := f[f"min_{key}"]) is not None:
            checks.append(_limit(f"min_{key}", b[key], floor, f"{text} {percent[key]}.", missing))
    if f["min_market_cap"] is not None:
        checks.append(_limit("min_market_cap", b["market_cap"], f["min_market_cap"],
                             f"Vale {b['market_cap']} USD.", "Sin valor de mercado en USD."))  # fmt: skip
    if f["min_dollar_volume"] is not None:
        checks.append(_limit("min_dollar_volume", b["dollar_volume"], f["min_dollar_volume"],
                             f"Negocia {b['dollar_volume'] or 0:.0f} USD al día.", "Sin volumen reciente guardado."))  # fmt: skip
    for key in ("sector", "country"):
        if f[key] is not None:
            checks.append(_same(key, b[key], f[key]))
    return checks


def _evaluate_instrument(user, instrument, f, today):
    years = latest_years(instrument, as_of=f["as_of"])
    if not years:
        return None
    cur, prev = years[0], (years[1] if len(years) > 1 else None)
    if instrument.sector_kind == "bank":
        fscore = piotroski.not_applicable("Sector financiero: el F-Score original lo excluye.")
    else:
        fscore = piotroski.evaluate(
            _as_dict(cur),
            _as_dict(prev) if prev else None,
            cur.fiscal_year,
            prev.fiscal_year if prev else None,
        )

    quote = _price_for(instrument, f["as_of"])
    price = quote[0] if quote else None
    price_age = (today - _day(quote[2])).days if quote else None
    valuation = _valuation_for(user, instrument, price, f["as_of"], _day(quote[2]) if quote else None)
    margin = valuation["margin_of_safety"] if valuation else None
    fcf = cur.free_cash_flow
    debt_ratio = _ratio(
        cur.total_debt if cur.total_debt is not None else cur.long_term_debt, cur.total_assets
    )
    current_ratio = _ratio(cur.current_assets, cur.current_liabilities)
    # Ventas de otro año solo se comparan si es el anterior y está en la misma moneda.
    consecutive = (
        prev is not None and prev.fiscal_year == cur.fiscal_year - 1 and prev.currency == cur.currency
    )
    growth = (
        _ratio(cur.revenue - prev.revenue, prev.revenue)
        if consecutive and cur.revenue is not None and prev.revenue
        else None
    )
    anchor = cur.published_at or cur.period_end
    fin_months = _months_between(anchor, today)
    coverage = Decimal(sum(1 for k in KEY_FIELDS if getattr(cur, k) is not None)) / Decimal(len(KEY_FIELDS))

    ticker = next(
        iter(instrument.identifiers.filter(kind="TICKER").values_list("value", flat=True)), instrument.name
    )
    business = _business(instrument, ticker, years, quote, f, today)
    checks = _business_checks(business, f)
    if f["min_fscore"] is not None:
        if fscore["status"] == "no_aplica":
            checks.append(_check("min_fscore", None, "F-Score no aplica a este sector."))
        elif fscore["status"] == "no_evaluable" or (
            fscore["status"] == "parcial" and not f["allow_partial_fscore"]
        ):
            checks.append(
                _check(
                    "min_fscore",
                    None,
                    f"F-Score {fscore['status']} ({fscore['evaluable_criteria']}/9 criterios).",
                )
            )
        else:
            checks.append(
                _check(
                    "min_fscore",
                    fscore["score"] >= f["min_fscore"],
                    f"F-Score {fscore['score']} (mínimo {f['min_fscore']}).",
                )
            )
    if f["min_margin_of_safety"] is not None:
        checks.append(_check("min_margin_of_safety", None if margin is None else margin >= f["min_margin_of_safety"],
                             "Sin valoración guardada o sin precio." if margin is None else f"Margen {margin:.1%}."))  # fmt: skip
    if f["require_positive_fcf"]:
        checks.append(_check("require_positive_fcf", None if fcf is None else fcf > 0, "Sin flujo operativo o capex." if fcf is None else f"FCF {fcf}."))  # fmt: skip
    if f["max_debt_to_assets"] is not None:
        checks.append(_check("max_debt_to_assets", None if debt_ratio is None else debt_ratio <= f["max_debt_to_assets"],
                             "Sin datos de deuda." if debt_ratio is None else f"Deuda/activos {debt_ratio:.1%}."))  # fmt: skip
    if f["min_revenue_growth"] is not None:
        checks.append(_check("min_revenue_growth", None if growth is None else growth >= f["min_revenue_growth"],
                             "Sin dos años consecutivos en la misma moneda." if growth is None else f"Ventas {growth:+.1%}."))  # fmt: skip
    if f["require_fresh_data"]:
        checks.append(
            _check(
                "require_fresh_data", fin_months <= STALE_MONTHS, f"Estados de hace {fin_months:.0f} meses."
            )
        )

    failed = [c["filter"] for c in checks if c["passed"] is False]
    missing = [c["filter"] for c in checks if c["passed"] is None]
    return {
        "instrument": instrument.id,
        "ticker": ticker,
        "name": instrument.name,
        "sector_kind": instrument.sector_kind,
        "passed": not failed and not missing,
        "failed_filters": failed,
        "missing_data_filters": missing,
        "checks": checks,
        "fscore": fscore,
        "metrics": {
            "free_cash_flow": fcf,
            "debt_to_assets": debt_ratio,
            "current_ratio": current_ratio,
            "revenue_growth": growth,
            "margin_of_safety": margin,
            "price": price,
            **business,
        },
        "ratings": _ratings(
            fscore, margin, growth, debt_ratio, current_ratio, coverage, fin_months, price_age
        ),
        "data_refs": {
            "fiscal_year": cur.fiscal_year,
            "currency": cur.currency,
            "version": cur.version,
            "published_at": cur.published_at,
            "source": cur.source,
            "price": {"provider": quote[1], "observed_at": quote[2]} if quote else None,
            "valuation_id": valuation["id"] if valuation else None,
        },
    }


def run_screen(user, raw_params: dict) -> dict:
    f = parse_params(raw_params)
    today = f["as_of"] or date.today()
    universe = (
        Instrument.objects.filter(asset_class__in=["STOCK", "ADR"], research_only=False)
        .prefetch_related("identifiers")
        .order_by("id")
    )
    rows, no_data = [], []
    for ins in universe:
        row = _evaluate_instrument(user, ins, f, today)
        if row is None:
            tickers = InstrumentIdentifier.objects.filter(instrument=ins, kind="TICKER").values_list(
                "value", flat=True
            )
            no_data.append(next(iter(tickers), ins.name))
        else:
            rows.append(row)
    candidates = sorted(
        (r for r in rows if r["passed"]),
        key=lambda r: (
            r["metrics"]["margin_of_safety"] is None,
            -(r["metrics"]["margin_of_safety"] or 0),
            -(r["fscore"]["score"] or 0),
        ),
    )
    params_out = {k: (v.isoformat() if isinstance(v, date) else v) for k, v in f.items()}
    return plain(
        {
            "model_version": MODEL_VERSION,
            "params": params_out,
            "coverage": {
                "universe": universe.count(),
                "with_financials": len(rows),
                "passed": len(candidates),
                "without_financials": no_data,
            },
            "candidates": [r["ticker"] for r in candidates],
            "rows": rows,
            "consensus": {"enabled": False, "reason": CONSENSUS_NOTE},
            "disclaimer": "Lista para INVESTIGAR; no es una recomendación de compra ni asesoría de inversión.",
        }
    )
