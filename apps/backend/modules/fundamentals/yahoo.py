"""Estados financieros ANUALES desde Yahoo Finance (no oficial, sin clave). Solo se envía el símbolo.

Existe para no depender de la SEC, que exige un contacto y no cubre a quien presenta 20-F (TSM, SAP, SPOT…).

* Trae unos cuatro ejercicios, en la moneda en que informa la empresa. El cierre viene redondeado a fin de mes y sin
  fecha de publicación: por eso una corrida del Screener «hasta una fecha» pasada no usa estos datos.
* Ingresos = utilidad bruta + costo de ventas. El «ingreso operativo» de Yahoo deja fuera descuentos u otros ingresos en
  algunas empresas: solo se usa si en otro ejercicio de la misma emisora coincide con aquella suma. Si no, queda vacío.
* EBITDA = utilidad de operación + depreciación y amortización, igual que en `sec.py`.
* Acciones = las que están en circulación al cierre, ya ajustadas por los splits conocidos el día de la descarga.
* La misma consulta trae los últimos 12 meses y los balances trimestrales, para los múltiplos de hoy.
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
FLOWS = ("gross_profit", "operating_income", "net_income", "cfo", "capex")
BALANCE = ("total_debt", "cash", "equity", "shares_outstanding")
TYPES = (
    *(f"annual{name}" for name in (*FIELDS.values(), *AUXILIARY.values())),
    *(f"trailing{name}" for name in (*(FIELDS[k] for k in FLOWS), *AUXILIARY.values())),
    *(f"quarterly{FIELDS[k]}" for k in BALANCE),
)
NOT_NEGATIVE = (
    "total_assets",
    "current_assets",
    "current_liabilities",
    "long_term_debt",
    "total_debt",
    "cash",
)
AGREES = Decimal("0.01")
LAG_DAYS = 200  # el balance puede ir un trimestre detrás de los resultados; más, ya no es de la misma época


class NoStatements(ProviderError):
    """Yahoo respondió, pero no tiene estados anuales de esa emisora."""


def _series(result: list, prefix="annual", period="12M") -> tuple[dict, dict]:
    """({campo: {cierre: valor}}, {cierre: moneda}). Lo que no se entiende se omite."""
    names = {f"{prefix}{v}": k for k, v in {**FIELDS, **AUXILIARY}.items()}
    out, currencies = {}, {}
    for block in result:
        for kind, field in names.items():
            for item in (block.get(kind) if isinstance(block, dict) else None) or []:
                try:
                    if item["periodType"] != period:
                        continue
                    end, currency = date.fromisoformat(item["asOfDate"]), str(item["currencyCode"]).upper()
                    value = Decimal(str(item["reportedValue"]["raw"])).quantize(Decimal(1))
                except (KeyError, TypeError, ValueError, InvalidOperation):
                    continue
                if currencies.setdefault(end, currency) == currency:
                    out.setdefault(field, {})[end] = value
    return out, currencies


def _revenue(s: dict, known: dict | None = None) -> dict:
    """{cierre: ingresos}. `known`: los ejercicios anuales, que también sirven para comprobar el «ingreso operativo»."""
    total, operating = s.get("total_revenue", {}), s.get("operating_revenue", {})
    gross, cost = s.get("gross_profit", {}), s.get("cost", {})
    added = {end: gross[end] + cost[end] for end in gross.keys() & cost.keys()}
    trusted = [
        abs(o["operating_revenue"][e] - o["gross_profit"][e] - o["cost"][e])
        <= abs(o["gross_profit"][e] + o["cost"][e]) * AGREES
        for o in (s, known or {})
        for e in o.get("operating_revenue", {}).keys()
        & o.get("gross_profit", {}).keys()
        & o.get("cost", {}).keys()
    ]
    return {**(operating if trusted and all(trusted) else {}), **added, **total}


def _result(payload) -> list:
    body = payload.get("timeseries") if isinstance(payload, dict) else None
    if not isinstance(body, dict) or not isinstance(body.get("result"), list):
        raise ProviderError("Respuesta de Yahoo con formato inesperado.", transient=True)
    return body["result"]


def _clean(row: dict, depreciation) -> dict:
    """Signos y EBITDA; lo imposible queda vacío."""
    if "capex" in row:
        row["capex"] = abs(row["capex"])
    if "operating_income" in row and depreciation is not None:
        row["ebitda"] = row["operating_income"] + depreciation
    for field in NOT_NEGATIVE:
        if row.get(field, 0) < 0:
            del row[field]
    if row.get("shares_outstanding", 1) <= 0:
        del row["shares_outstanding"]
    return row


def trailing_figures(payload: dict) -> dict | None:
    """Los últimos 12 meses con el balance trimestral más reciente, o None si Yahoo no da ambos en la misma moneda."""
    result = _result(payload)
    flows, currencies = _series(result, "trailing", "TTM")
    sheets, sheet_currencies = _series(result, "quarterly", "3M")
    closes = sheets.get("equity", {}).keys() & sheets.get("shares_outstanding", {}).keys()
    if not flows.get("net_income") or not closes:
        return None
    end, sheet = max(flows["net_income"]), max(closes)
    if currencies[end] != sheet_currencies[sheet] or abs((end - sheet).days) > LAG_DAYS:
        return None
    row = {k: flows[k][end] for k in FLOWS if end in flows.get(k, {})}
    row |= {k: sheets[k][sheet] for k in BALANCE if sheet in sheets.get(k, {})}
    row = _clean(row, flows.get("depreciation", {}).get(end))
    before = [d for d in sheets["equity"] if 350 <= (sheet - d).days <= 380]
    return {
        "period_end": end,
        "balance_end": sheet,
        "currency": currencies[end],
        "revenue": _revenue(flows, _series(result)[0]).get(end),
        "equity_prev": sheets["equity"][before[0]] if before else None,
        **{k: row.get(k) for k in ("net_income", "cfo", "capex", "ebitda", *BALANCE)},
    }


def annual_rows(ticker: str, payload: dict) -> list[dict]:
    """Filas para `import_financials`, del ejercicio más reciente al más antiguo."""
    series, currencies = _series(_result(payload))
    revenue = _revenue(series)
    rows = {}
    for end in sorted(series.get("net_income", {}).keys() | revenue.keys(), reverse=True):
        row = {field: series[field][end] for field in FIELDS if end in series.get(field, {})}
        if end in revenue:
            row["revenue"] = revenue[end]
        row = _clean(row, series.get("depreciation", {}).get(end))
        # Si cambió el cierre fiscal puede haber dos en el mismo año: se queda el más reciente.
        rows.setdefault(_fiscal_year(end), {
            "ticker": ticker.upper(), "fiscal_year": _fiscal_year(end), "period_end": end.isoformat(),
            "currency": currencies[end], **{k: str(v) for k, v in row.items()},
        })  # fmt: skip
    if not rows:
        raise NoStatements("Yahoo no tiene estados financieros anuales de esta emisora.")
    return list(rows.values())
