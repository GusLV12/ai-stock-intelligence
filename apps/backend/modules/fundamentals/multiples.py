"""Múltiplos de valuación con el último precio guardado.

Hay dos bases: el último EJERCICIO (la que usan el Screener y Fair Value) y la más reciente (`recent`), con los últimos
12 meses si se conocen y son posteriores a ese ejercicio. Un múltiplo con denominador ausente o no
positivo no se calcula: nunca se sustituye por cero. No consulta la red.

* Valor de mercado = precio × acciones diluidas promedio del ejercicio.
* ADR: `shares_outstanding` son las acciones ordinarias de los estados y se dividen entre `adr_ratio` (ordinarias por
  ADR). Sin esa razón no hay valor de mercado ni múltiplos que dependan de él.
* Si los estados están en otra moneda (TSM en TWD, SPOT en EUR), el precio se convierte con el último tipo de cambio
  guardado. Sin uno reciente solo salen los que no dependen del precio.
* Si hubo un split después de conocerse el número de acciones, se ajusta con los cierres guardados.
* EV = valor de mercado + deuda total − efectivo. No resta inversiones ni suma arrendamientos, interés minoritario
  o preferentes: en empresas con muchas inversiones el EV sale más alto que en otros sitios.
* ROE = utilidad entre el capital promedio del ejercicio y el anterior (el de cierre si falta el anterior o no era positivo).
"""

from datetime import date, timedelta
from decimal import Decimal
from statistics import median

from django.utils import timezone

from modules.instruments.known import peers_of
from modules.instruments.models import InstrumentIdentifier
from modules.pricing.models import FxRate
from modules.technical.quotes import latest_quote
from modules.technical.split_view import split_ratio

from .models import StatementCheck, TrailingFigures
from .services import latest_years

STALE_DAYS = 455  # quince meses: ya debería haber un ejercicio más reciente
TRAILING_DAYS = 270  # más viejos, ya deberían haber salido dos trimestres nuevos
NEWER_DAYS = 45  # los cierres vienen redondeados: con menos días es el mismo ejercicio
FX_DAYS = 10  # un tipo de cambio más viejo no se usa
TWO = Decimal("0.01")
MIN_FOR_MEDIAN = 3
FIGURES = ("revenue", "net_income", "equity", "ebitda", "cfo", "capex", "total_debt", "cash")
COMPARED = ("pe", "ps", "p_b", "p_fcf", "ev_ebitda", "net_debt_ebitda", "roe", "net_margin")


def _div(num, den):
    """num/den si ambos existen y el denominador es positivo."""
    if num is None or den is None or den <= 0:
        return None
    return num / den


def _average(current, previous):
    """Un capital anterior negativo no se promedia: dejaría un denominador casi nulo y un ROE desmesurado."""
    return current if previous is None or previous <= 0 else (current + previous) / 2


def ratios(price: Decimal | None, f: dict, is_adr: bool = False) -> dict:
    shares = f.get("shares_outstanding")
    if is_adr:  # el precio es por ADR: las acciones ordinarias se convierten a unidades de ADR
        ratio = f.get("adr_ratio")
        shares = None if shares is None or not ratio or ratio <= 0 else shares / ratio
    cap = None if price is None or shares is None or shares <= 0 else price * shares
    revenue, income, equity, ebitda = (f.get(k) for k in ("revenue", "net_income", "equity", "ebitda"))
    cfo, capex, debt, cash = (f.get(k) for k in ("cfo", "capex", "total_debt", "cash"))
    fcf = None if cfo is None or capex is None else cfo - capex
    net_debt = None if debt is None or cash is None else debt - cash
    ev = None if cap is None or net_debt is None else cap + net_debt
    values = {
        "market_cap": cap,
        "pe": _div(cap, income),
        "ps": _div(cap, revenue),
        "p_fcf": _div(cap, fcf),
        "p_b": _div(cap, equity),
        "ev_ebitda": _div(ev, ebitda),
        "net_margin": _div(income, revenue),
        "roe": None
        if equity is None or equity <= 0
        else _div(income, _average(equity, f.get("equity_prev"))),
        "net_debt_ebitda": _div(net_debt, ebitda),
    }
    return {k: None if v is None else v.quantize(TWO if k != "market_cap" else Decimal(1))
            if k not in ("net_margin", "roe") else (v * 100).quantize(TWO) for k, v in values.items()}  # fmt: skip


def price_of(instrument):
    quote = latest_quote(instrument)
    return (quote.price, quote.currency, quote.day, quote.provider) if quote else None


def fx_to(currency: str, base: str) -> tuple[Decimal, date] | None:
    """(unidades de `currency` por una de `base`, día). None si no hay uno reciente."""
    if currency == base:
        return Decimal(1), date.today()
    row = FxRate.objects.filter(base=base, quote=currency).first()
    day = timezone.localdate(row.observed_at) if row else None  # en UTC, desde las 6 p. m. ya sería mañana
    if row is None or day < timezone.localdate() - timedelta(days=FX_DAYS):
        return None
    return row.rate, day


def shares_today(fy, day: date) -> Decimal | None:
    """Acciones del ejercicio en la base del precio de `day`: Yahoo las da ajustadas al día de la descarga; la SEC, al de
    publicación. Lo capturado a mano se respeta."""
    if fy.shares_outstanding is None or fy.source not in ("YAHOO_UNOFFICIAL", "SEC_EDGAR"):
        return fy.shares_outstanding
    since = (
        timezone.localdate(fy.created_at)
        if fy.source == "YAHOO_UNOFFICIAL"
        else fy.published_at or fy.period_end
    )
    return fy.shares_outstanding * split_ratio(fy.instrument_id, since, day)


def _missing(instrument) -> str:
    check = StatementCheck.objects.filter(instrument=instrument).first()
    return check.reason if check and check.reason else "Sin estados financieros cargados."


def _values(instrument, data: dict, price: Decimal, fx: tuple | None) -> dict:
    values = ratios(price * fx[0] if fx else None, data, instrument.asset_class == "ADR")
    if values["market_cap"] is not None:
        values["market_cap"] = (values["market_cap"] / fx[0]).quantize(Decimal(1))
    return values


def trailing_of(instrument, years: list) -> TrailingFigures | None:
    """Los últimos 12 meses, si son más nuevos que el último ejercicio y no se quedaron viejos."""
    found = TrailingFigures.objects.filter(instrument=instrument).first()
    if found is None or (found.period_end - years[0].period_end).days < NEWER_DAYS:
        return None
    return None if (timezone.localdate() - found.period_end).days > TRAILING_DAYS else found


def _trailing_values(instrument, found, adr_ratio, price: Decimal, day: date, fx: tuple | None) -> dict:
    data = {k: getattr(found, k) for k in (*FIGURES, "equity_prev")} | {"adr_ratio": adr_ratio}
    shares = found.shares_outstanding
    if shares is not None:  # Yahoo las da ajustadas al día de la descarga
        shares *= split_ratio(instrument.id, timezone.localdate(found.fetched_at), day)
    return _values(instrument, data | {"shares_outstanding": shares}, price, fx)


def measure(instrument, years: list, price: Decimal, day: date, fx: tuple | None) -> dict:
    """Múltiplos del ejercicio más reciente de `years` con el precio de `day`. El valor de mercado, en la moneda del precio."""
    fy = years[0]
    data = {k: getattr(fy, k) for k in (*FIGURES, "adr_ratio")}
    data["shares_outstanding"] = shares_today(fy, day)
    previous = next((y for y in years[1:] if y.fiscal_year == fy.fiscal_year - 1), None)
    data["equity_prev"] = previous.equity if previous else None
    return _values(instrument, data, price, fx)


def _text(values: dict) -> dict:
    return {k: None if v is None else str(v) for k, v in values.items()}


def for_instrument(instrument, ticker: str) -> dict:
    out = {"instrument_id": instrument.id, "ticker": ticker, "name": instrument.name, "reason": None}
    years = latest_years(instrument)
    if instrument.asset_class not in ("STOCK", "ADR"):
        return {**out, "reason": "Los fondos y metales no tienen estados financieros."}
    if not years:
        return {**out, "reason": _missing(instrument)}
    fy, price = years[0], price_of(instrument)
    if price is None:
        return {**out, "reason": "Sin precio guardado."}
    value, currency, day, provider = price
    fx = fx_to(fy.currency, currency)
    values = measure(instrument, years, value, day, fx)
    found = trailing_of(instrument, years)
    recent = {
        "basis": "YEAR", "period_end": fy.period_end, "balance_end": fy.period_end, "source": fy.source, **_text(values)
    }  # fmt: skip
    if found:
        own_fx = fx_to(found.currency, currency)
        recent = {
            "basis": "TTM", "period_end": found.period_end, "balance_end": found.balance_end, "source": found.source,
            **_text(_trailing_values(instrument, found, fy.adr_ratio, value, day, own_fx)),
        }  # fmt: skip
    notes = []
    if instrument.asset_class == "ADR" and not fy.adr_ratio:
        notes.append(
            "Falta adr_ratio (acciones por ADR): sin él no se calculan P/E, P/S, P/FCF, P/B ni EV/EBITDA."
        )
    if fx is None:
        notes.append(
            f"Sus estados están en {fy.currency} y falta un tipo de cambio reciente: no salen los que usan el precio."
        )
    elif fy.currency != currency:
        notes.append(
            f"Sus estados están en {fy.currency}: precio convertido a {fx[0]:.4f} por {currency}, del {fx[1].isoformat()}."
        )
    return {
        **out,
        "price": str(value),
        "price_date": day,
        "price_provider": provider,
        "currency": currency,
        "fiscal_year": fy.fiscal_year,
        "period_end": fy.period_end,
        "source": fy.source,
        "stale": (date.today() - fy.period_end).days > STALE_DAYS,
        "note": " ".join(notes) or None,
        **_text(values),
        "recent": recent,
    }


def comparables(instrument, ticker: str) -> dict:
    """Múltiplos de las emisoras del mismo giro que ya están en el catálogo. No consulta la red.

    Las que solo existen para investigación no se muestran. La mediana excluye a la propia emisora y necesita al
    menos tres datos: con menos, una sola empresa la decidiría."""
    group, symbols = peers_of(ticker)
    idents = (
        InstrumentIdentifier.objects.filter(kind="TICKER", value__in=symbols, instrument__research_only=False)
        .exclude(instrument=instrument)
        .select_related("instrument")
        .order_by("value", "instrument_id")
    )
    rows, seen = [], set()
    for ident in idents:
        if ident.instrument_id not in seen:
            seen.add(ident.instrument_id)
            rows.append(for_instrument(ident.instrument, ident.value.upper()))

    def medians(sources: list) -> dict:
        out = {}
        for key in COMPARED:
            values = [Decimal(s[key]) for s in sources if s.get(key) is not None]
            out[key] = str(median(values).quantize(TWO)) if len(values) >= MIN_FOR_MEDIAN else None
        return out

    return {
        "group": group,
        "rows": rows,
        "median": medians(rows),
        "median_recent": medians([r["recent"] for r in rows if "recent" in r]),
        "min_for_median": MIN_FOR_MEDIAN,
    }
