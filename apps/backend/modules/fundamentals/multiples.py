"""Múltiplos de valuación con el último año fiscal publicado y el último precio guardado.

Son cifras ANUALES (último ejercicio), no de los últimos doce meses. Un múltiplo con denominador ausente o no
positivo no se calcula: nunca se sustituye por cero. No consulta la red.

* Valor de mercado = precio × acciones diluidas promedio del ejercicio.
* ADR: `shares_outstanding` son las acciones ordinarias de los estados y se dividen entre `adr_ratio` (ordinarias por
  ADR). Sin esa razón no hay valor de mercado ni múltiplos que dependan de él.
* EV = valor de mercado + deuda total − efectivo. No resta inversiones ni suma arrendamientos, interés minoritario
  o preferentes: en empresas con muchas inversiones el EV sale más alto que en otros sitios.
* ROE = utilidad entre el capital promedio del ejercicio y el anterior (el de cierre si solo hay uno).
"""

from datetime import date
from decimal import Decimal

from modules.pricing.models import DailyClose
from modules.pricing.services import latest_price

from .services import latest_years

STALE_DAYS = 455  # quince meses: ya debería haber un ejercicio más reciente
TWO = Decimal("0.01")


def _div(num, den):
    """num/den si ambos existen y el denominador es positivo."""
    if num is None or den is None or den <= 0:
        return None
    return num / den


def _average(current, previous):
    return current if previous is None else (current + previous) / 2


def ratios(price: Decimal, f: dict, is_adr: bool = False) -> dict:
    shares = f.get("shares_outstanding")
    if is_adr:  # el precio es por ADR: las acciones ordinarias se convierten a unidades de ADR
        ratio = f.get("adr_ratio")
        shares = None if shares is None or not ratio or ratio <= 0 else shares / ratio
    cap = None if shares is None or shares <= 0 else price * shares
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
    live = latest_price(instrument)
    close = DailyClose.objects.filter(instrument=instrument).order_by("-date", "-id").first()
    if live and (close is None or live.observed_at.date() >= close.date):
        return live.price, live.currency, live.observed_at.date(), live.provider
    if close:
        return close.close, close.currency, close.date, close.provider
    return None


def for_instrument(instrument, ticker: str) -> dict:
    out = {"instrument_id": instrument.id, "ticker": ticker, "name": instrument.name, "reason": None}
    years = latest_years(instrument)
    if instrument.asset_class not in ("STOCK", "ADR"):
        return {**out, "reason": "Los fondos y metales no tienen estados financieros."}
    if not years:
        return {**out, "reason": "Sin estados financieros cargados."}
    fy, price = years[0], price_of(instrument)
    if price is None:
        return {**out, "reason": "Sin precio guardado."}
    value, currency, day, provider = price
    if currency != fy.currency:
        return {**out, "reason": f"El precio está en {currency} y los estados en {fy.currency}."}
    data = {k: getattr(fy, k) for k in ("revenue", "net_income", "equity", "ebitda", "cfo", "capex",
                                        "total_debt", "cash", "shares_outstanding", "adr_ratio")}  # fmt: skip
    is_adr = instrument.asset_class == "ADR"
    previous = next((y for y in years[1:] if y.fiscal_year == fy.fiscal_year - 1), None)
    data["equity_prev"] = previous.equity if previous else None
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
        "note": "Falta adr_ratio (acciones por ADR): sin él no se calculan P/E, P/S, P/FCF, P/B ni EV/EBITDA."
        if is_adr and not data["adr_ratio"]
        else None,
        **{k: None if v is None else str(v) for k, v in ratios(value, data, is_adr).items()},
    }
