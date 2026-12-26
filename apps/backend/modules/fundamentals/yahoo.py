"""Estados financieros ANUALES desde Yahoo Finance (no oficial, sin clave). Solo se envía el símbolo.

Existe para no depender de la SEC, que exige un contacto y no cubre a quien presenta 20-F (TSM, SAP, SPOT…).

* Trae unos cuatro ejercicios, en la moneda en que informa la empresa. El cierre viene redondeado a fin de mes y sin
  fecha de publicación: por eso una corrida del Screener «hasta una fecha» pasada no usa estos datos.
* Ingresos = utilidad bruta + costo de ventas. El «ingreso operativo» de Yahoo deja fuera descuentos u otros ingresos en
  algunas empresas: solo se usa si en otro ejercicio de la misma emisora coincide con aquella suma. Si no, queda vacío.
* EBITDA = utilidad de operación + depreciación y amortización, igual que en `sec.py`.
* Acciones = las que están en circulación al cierre, ya ajustadas por los splits conocidos el día de la descarga.
"""

from datetime import date
from decimal import Decimal, InvalidOperation

from modules.pricing.providers import ProviderError

from .sec import _fiscal_year

SOURCE = "YAHOO_UNOFFICIAL"
FIELDS = {
    "gross_profit": "GrossProfit",
    "operating_income": "OperatingIncome",
    "net_income": "NetIncomeCommonStockholders",
    "cfo": "OperatingCashFlow",
    "capex": "CapitalExpenditure",
    "total_assets": "TotalAssets",
    "current_assets": "CurrentAssets",
    "current_liabilities": "CurrentLiabilities",
    "long_term_debt": "LongTermDebt",
    "total_debt": "TotalDebt",
    "cash": "CashAndCashEquivalents",
    "shares_outstanding": "OrdinarySharesNumber",
    "equity": "StockholdersEquity",
}
AUXILIARY = {
    "total_revenue": "TotalRevenue",
    "operating_revenue": "OperatingRevenue",
    "cost": "CostOfRevenue",
    "depreciation": "ReconciledDepreciation",
}
TYPES = tuple(f"annual{name}" for name in (*FIELDS.values(), *AUXILIARY.values()))
NOT_NEGATIVE = (
    "total_assets",
    "current_assets",
    "current_liabilities",
    "long_term_debt",
    "total_debt",
    "cash",
)
AGREES = Decimal("0.01")


class NoStatements(ProviderError):
    """Yahoo respondió, pero no tiene estados anuales de esa emisora."""


def _series(result: list) -> tuple[dict, dict]:
    """({campo: {cierre: valor}}, {cierre: moneda}). Lo que no se entiende se omite."""
    names = {f"annual{v}": k for k, v in {**FIELDS, **AUXILIARY}.items()}
    out, currencies = {}, {}
    for block in result:
        for kind, field in names.items():
            for item in (block.get(kind) if isinstance(block, dict) else None) or []:
                try:
                    if item["periodType"] != "12M":
                        continue
                    end, currency = date.fromisoformat(item["asOfDate"]), str(item["currencyCode"]).upper()
                    value = Decimal(str(item["reportedValue"]["raw"])).quantize(Decimal(1))
                except (KeyError, TypeError, ValueError, InvalidOperation):
                    continue
                if currencies.setdefault(end, currency) == currency:
                    out.setdefault(field, {})[end] = value
    return out, currencies


def _revenue(s: dict) -> dict:
    total, operating = s.get("total_revenue", {}), s.get("operating_revenue", {})
    gross, cost = s.get("gross_profit", {}), s.get("cost", {})
    added = {end: gross[end] + cost[end] for end in gross.keys() & cost.keys()}
    shared = added.keys() & operating.keys()
    trusted = shared and all(abs(operating[e] - added[e]) <= abs(added[e]) * AGREES for e in shared)
    return {**(operating if trusted else {}), **added, **total}


def annual_rows(ticker: str, payload: dict) -> list[dict]:
    """Filas para `import_financials`, del ejercicio más reciente al más antiguo."""
    body = payload.get("timeseries") if isinstance(payload, dict) else None
    if not isinstance(body, dict) or not isinstance(body.get("result"), list):
        raise ProviderError("Respuesta de Yahoo con formato inesperado.", transient=True)
    series, currencies = _series(body["result"])
    revenue = _revenue(series)
    rows = {}
    for end in sorted(series.get("net_income", {}).keys() | revenue.keys(), reverse=True):
        row = {field: series[field][end] for field in FIELDS if end in series.get(field, {})}
        if end in revenue:
            row["revenue"] = revenue[end]
        if "capex" in row:
            row["capex"] = abs(row["capex"])
        if "operating_income" in row and end in series.get("depreciation", {}):
            row["ebitda"] = row["operating_income"] + series["depreciation"][end]
        for field in NOT_NEGATIVE:
            if row.get(field, 0) < 0:
                del row[field]
        if row.get("shares_outstanding", 1) <= 0:
            del row["shares_outstanding"]
        # Si cambió el cierre fiscal puede haber dos en el mismo año: se queda el más reciente.
        rows.setdefault(_fiscal_year(end), {
            "ticker": ticker.upper(), "fiscal_year": _fiscal_year(end), "period_end": end.isoformat(),
            "currency": currencies[end], **{k: str(v) for k, v in row.items()},
        })  # fmt: skip
    if not rows:
        raise NoStatements("Yahoo no tiene estados financieros anuales de esta emisora.")
    return list(rows.values())
