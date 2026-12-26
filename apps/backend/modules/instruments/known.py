"""Clase de las emisoras de EE. UU. que el reporte de GBM no distingue: las entrega todas como acciones.

Solo lo comprobado. ASML (acciones registradas en Nueva York) y NU (acciones ordinarias) no son ADR."""

ADR = frozenset({"SAP", "SONY", "TSM"})
# Acciones ordinarias que representa cada ADR. Es un dato público de cada programa; cambia muy rara vez.
ADR_RATIO = {"SAP": 1, "SONY": 1, "TSM": 5}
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
    "Software": ("ADBE", "CRM", "CRWD", "IBM", "INTU", "MSFT", "ORCL", "PLTR", "SAP"),
    "Publicidad en internet": ("GOOG", "GOOGL", "META"),
    "Comercio y plataformas": ("AMZN", "MELI", "UBER"),
    "Entretenimiento": ("CMCSA", "DIS", "NFLX", "SONY", "SPOT", "TTWO"),
    "Pagos": ("AXP", "MA", "V"),
    "Banca": ("BAC", "GS", "JPM", "MS", "NU", "WFC"),
    "Seguros de salud": ("CI", "UNH"),
    "Farmacéuticas y biotecnología": ("ABBV", "AMGN", "HALO", "JNJ", "LLY", "MRK", "PFE"),
    "Equipo médico": ("ABT", "ISRG", "TMO"),
    "Electricidad": ("CEG", "DUK", "NEE", "SO"),
    "Petróleo y gas": ("COP", "CVX", "XOM"),
    "Restaurantes": ("MCD", "SBUX"),
    "Bebidas y consumo básico": ("KO", "PEP", "PG"),
    "Tiendas": ("COST", "HD", "LOW", "TGT", "WMT"),
}


# País de la sede principal. Las demás de `PEER_GROUPS` y estas otras son de Estados Unidos.
ABROAD = {
    "ASML": "Países Bajos", "MELI": "Uruguay", "NU": "Brasil", "SAP": "Alemania", "SONY": "Japón",
    "SPOT": "Suecia", "TSM": "Taiwán",
}  # fmt: skip
OTHER_US = frozenset({
    "BA", "BRK-B", "CAT", "CSCO", "DE", "GE", "HON", "IONQ",
    "LMT", "MMM", "MP", "NKE", "T", "TMUS", "TSLA", "UPS", "VZ",
})  # fmt: skip

METALS, OTHER_FUNDS, UNGROUPED = "Oro y plata", "Otros fondos", "Sin clasificar"


def industry_of(ticker: str, asset_class: str) -> str:
    """Sector con el que se agrupa la cartera. Un fondo no se reparte entre los sectores de lo que contiene."""
    symbol = ticker.strip().upper()
    if asset_class in (
        "CASH",
        "CRYPTO",
    ):  # por la clase y no por el símbolo: existe una emisora que cotiza como CASH
        return asset_class
    if symbol in METAL_FUNDS:
        return METALS
    if asset_class == "ETF":
        return OTHER_FUNDS
    return peers_of(symbol)[0] or UNGROUPED


def country_of(ticker: str) -> str | None:
    """País de la sede; None si la app no lo tiene registrado."""
    symbol = ticker.strip().upper()
    if symbol in ABROAD:
        return ABROAD[symbol]
    return "Estados Unidos" if symbol in OTHER_US or peers_of(symbol)[0] else None


def peers_of(ticker: str) -> tuple[str | None, tuple[str, ...]]:
    """(giro, símbolos parecidos sin el propio); (None, ()) si la app no la tiene agrupada."""
    symbol = ticker.strip().upper()
    for group, members in PEER_GROUPS.items():
        if symbol in members:
            return group, tuple(t for t in members if t != symbol)
    return None, ()
