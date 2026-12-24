"""Clase de las emisoras de EE. UU. que el reporte de GBM no distingue: las entrega todas como acciones.

Solo lo comprobado. ASML (acciones registradas en Nueva York) y NU (acciones ordinarias) no son ADR."""

ADR = frozenset({"SAP", "SONY", "TSM"})
# Fondos y fideicomisos cotizados: no se valoran como una empresa.
FUNDS = frozenset({"GLDM", "PSLV", "VOO", "VWO"})
METAL_FUNDS = frozenset({"GLDM", "PSLV"})  # guardan oro o plata: no contienen empresas


def asset_class_for(ticker: str, default: str = "STOCK") -> str:
    symbol = ticker.strip().upper()
    return "ADR" if symbol in ADR else "ETF" if symbol in FUNDS else default


def sector_kind_for(ticker: str) -> str:
    """Un banco no se valora con flujos de caja ni múltiplos de una empresa industrial."""
    return "bank" if ticker.strip().upper() in PEER_GROUPS["Banca"] else "non_financial"


# Agrupación propia por giro, para poner juntas emisoras parecidas. No es una clasificación oficial (GICS o SIC).
PEER_GROUPS = {
    "Semiconductores": ("AMD", "ASML", "AVGO", "INTC", "MU", "NVDA", "QCOM", "TSM", "TXN"),
    "Software": ("ADBE", "CRM", "IBM", "INTU", "MSFT", "ORCL", "PLTR", "SAP"),
    "Publicidad en internet": ("GOOG", "GOOGL", "META"),
    "Comercio y plataformas": ("AMZN", "MELI", "UBER"),
    "Entretenimiento": ("CMCSA", "DIS", "NFLX", "SONY", "TTWO"),
    "Pagos": ("AXP", "MA", "V"),
    "Banca": ("BAC", "GS", "JPM", "MS", "NU", "WFC"),
    "Seguros de salud": ("CI", "UNH"),
    "Farmacéuticas y biotecnología": ("ABBV", "AMGN", "HALO", "JNJ", "LLY", "MRK", "PFE"),
    "Equipo médico": ("ABT", "ISRG", "TMO"),
    "Electricidad": ("CEG", "DUK", "NEE", "SO"),
    "Restaurantes": ("MCD", "SBUX"),
    "Bebidas y consumo básico": ("KO", "PEP", "PG"),
    "Tiendas": ("COST", "HD", "LOW", "TGT", "WMT"),
}


def peers_of(ticker: str) -> tuple[str | None, tuple[str, ...]]:
    """(giro, símbolos parecidos sin el propio); (None, ()) si la app no la tiene agrupada."""
    symbol = ticker.strip().upper()
    for group, members in PEER_GROUPS.items():
        if symbol in members:
            return group, tuple(t for t in members if t != symbol)
    return None, ()
