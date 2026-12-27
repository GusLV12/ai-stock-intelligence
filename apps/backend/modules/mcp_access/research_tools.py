"""Investigación de una emisora por MCP. Solo lectura y sin tu cartera: no dice si la tienes, cuánto pesa ni qué
concluiste. Reutiliza los cálculos de la ficha y de Fair Value; no guarda nada."""

from rest_framework.exceptions import APIException, NotFound

from modules.fundamentals.multiples import comparables, for_instrument, price_of
from modules.fundamentals.statements import fair_value_inputs, history
from modules.instruments.known import UNGROUPED, industry_of
from modules.intelligence.decision import estimated_value, trend
from modules.intelligence.performance import performance
from modules.intelligence.price_range import locate, shown
from modules.intelligence.risk_api import _floats_to_decimal
from modules.intelligence.sheet_api import _instrument
from modules.valuations.api import calculate_fair_value as _fair_value
from modules.valuations.fair_value import plain

from .services import McpError

# El precio de un reporte del broker delataría que la emisora está (o estuvo) en la cartera.
REPORTED = "GBM_REPORT"
RECORDED = "PRECIO_REGISTRADO"
MAX_ASSUMPTIONS = 20_000


def _find(ticker):
    text = ticker.strip().upper() if isinstance(ticker, str) else ""
    if not text or len(text) > 20:
        raise McpError("Indica un ticker.")
    try:
        return text, _instrument(text)
    except NotFound as exc:
        raise McpError(str(exc.detail)) from None


def _hide(value):
    if isinstance(value, dict):
        return {k: _hide(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_hide(v) for v in value]
    return RECORDED if value == REPORTED else value


def analyze_stock(cred, ticker: str) -> dict:
    """Lo que la app sabe de una emisora: precio, múltiplos, negocio, tendencia, rendimiento y tu última valuación."""
    ticker, instrument = _find(ticker)
    price = price_of(instrument)
    value, currency, day, provider = price or (None, instrument.currency, None, None)
    row = {"ticker": ticker, "currency": currency, "instrument_id": instrument.id, "price": value, "day": day,
           "average_cost": None}  # fmt: skip
    sector = industry_of(ticker, instrument.asset_class)
    out = {
        "ticker": ticker,
        "name": instrument.name,
        "asset_class": instrument.asset_class,
        "sector": None if sector == UNGROUPED else sector,
        "price": None
        if price is None
        else {"value": value, "currency": currency, "date": day, "provider": provider},
        "range_52_weeks": shown(locate([row], {})[0]),
        "trend": trend(instrument),
        "performance": performance(instrument, ticker),
        "multiples": for_instrument(instrument, ticker),
        "peers": comparables(instrument, ticker),
        "annual_results": history(instrument),
        "fair_value_inputs": fair_value_inputs(instrument),
        "last_saved_valuation": estimated_value(cred.owner, instrument, price),
        "disclaimer_mcp": "Datos guardados en la app, con su fecha y su fuente; no son en tiempo real ni una recomendación. "
        "No incluye nada de tu cartera.",
    }
    return _hide(plain(_floats_to_decimal(out)))


def _reason(detail) -> str:
    if isinstance(detail, dict):
        return " ".join(f"{'' if k == 'detail' else f'{k}: '}{_reason(v)}" for k, v in detail.items())
    return " ".join(_reason(d) for d in detail) if isinstance(detail, list) else str(detail)


def calculate_fair_value(cred, assumptions: dict, ticker: str | None = None) -> dict:
    """Fair Value con los supuestos recibidos. Con `ticker` toma el precio guardado, la clase y la moneda."""
    if not isinstance(assumptions, dict) or not assumptions:
        raise McpError("assumptions debe ser un objeto con los supuestos.")
    if len(str(assumptions)) > MAX_ASSUMPTIONS:
        raise McpError("Demasiados supuestos.")
    data = {k: v for k, v in assumptions.items() if k not in ("instrument", "label")}
    if ticker is not None:
        _, instrument = _find(ticker)
        data["instrument"] = instrument.id
    try:
        _, _, output = _fair_value(data)
    except APIException as exc:
        raise McpError(_reason(exc.detail)) from None
    return _hide(output) | {
        "disclaimer_mcp": "Resultado de los supuestos recibidos: con otros cambia. No se guarda y no es una recomendación."
    }
