"""Clase de las emisoras de EE. UU. que el reporte de GBM no distingue: las entrega todas como acciones.

Solo lo comprobado. No van aquí ASML (acciones registradas en Nueva York) ni NU (acciones ordinarias)."""

ADR = frozenset({"SAP", "SONY", "TSM"})
FUNDS = frozenset({"GLDM", "PSLV", "VOO"})  # fondos y fideicomisos cotizados: no se valoran como una empresa


def asset_class_for(ticker: str, default: str = "STOCK") -> str:
    symbol = ticker.strip().upper()
    return "ADR" if symbol in ADR else "ETF" if symbol in FUNDS else default
