"""Catálogo de herramientas del asistente local. Son las MISMAS funciones de lectura que expone el MCP;
el LLM nunca calcula: solo decide qué herramienta llamar y explica sus resultados."""

import json
from types import SimpleNamespace

from modules.accounts.models import InvestmentAccount
from modules.mcp_access import tools
from modules.mcp_access.services import McpError

from .brief import brief
from .documents import missing_words, search

MAX_RESULT_CHARS = 4_500  # ~2,000 tokens: con las reglas y la respuesta caben en los 4,096 del modelo local

TOOL_SPECS = [
    {
        "type": "function",
        "function": {
            "name": "portfolio_summary",
            "description": (
                "Totales del portafolio por moneda (costo, valor de mercado, ganancia no realizada y realizada, "
                "efectivo), total en MXN de referencia, rendimiento XIRR y fuente/antigüedad de los precios. En "
                "ledger_cash_flows: dividendos cobrados, retenciones, depósitos y retiros registrados en el libro entre "
                "dos fechas (no es un saldo)."
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_positions",
            "description": (
                "Posiciones abiertas: emisora, títulos, costo promedio, precio con proveedor y antigüedad, "
                "valor, ganancia no realizada y peso en el portafolio."
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "portfolio_results",
            "description": (
                "Cuánto dinero se ha metido y cuánto se ha ganado o perdido, en total y con cada emisora (ventas, lo que "
                "se conserva y dividendos), y la comparación con el S&P 500."
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "portfolio_exposure",
            "description": "En qué sectores, clases y emisoras está concentrado el dinero, en porcentaje.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_transactions",
            "description": (
                "Compras y ventas en un periodo. start y end son fechas ISO (YYYY-MM-DD); "
                "por defecto, los últimos 90 días; máximo 366 días."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "start": {"type": "string", "description": "Fecha inicial ISO, p. ej. 2026-01-01"},
                    "end": {"type": "string", "description": "Fecha final ISO (incluye todo el día)"},
                    "limit": {"type": "integer", "description": "Máximo de filas (1-200)"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_documents",
            "description": (
                "Busca en los documentos que el usuario cargó (informes, reportes, PDF) y devuelve fragmentos "
                "textuales con documento y página. Úsala si pregunta qué dice un documento o informe."
            ),
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string", "description": "Palabras clave de la pregunta"}},
                "required": ["query"],
            },
        },
    },
]


def search_documents(cred, query: str = "") -> dict:
    passages = search(cred.owner, str(query)[:500])
    if not passages:
        note = "Ningún fragmento de los documentos cargados coincide con la pregunta."
    elif missing := missing_words(str(query)[:500], passages):
        note = (
            f"Los fragmentos no mencionan: {', '.join(missing)}. Si la respuesta depende de eso, di que el documento no "
            "lo dice; no respondas cero ni ninguna otra cifra."
        )
    else:
        note = None
    return {"note": note, "passages": passages}


_FUNCS = {
    "portfolio_summary": (tools.portfolio_summary, set()),
    "list_positions": (tools.list_positions, set()),
    "portfolio_results": (tools.portfolio_results, set()),
    "portfolio_exposure": (tools.portfolio_exposure, set()),
    "get_transactions": (tools.get_transactions, {"start", "end", "limit"}),
    "search_documents": (search_documents, {"query"}),
}


def _scope_for(user):
    """Alcance local: todas las cuentas del usuario (el asistente corre con su sesión, no con una clave MCP)."""
    return SimpleNamespace(owner=user, accounts=InvestmentAccount.objects.filter(owner=user))


def execute_tool(user, name: str, arguments) -> dict:
    """Devuelve {'ok': bool, 'data'|'error': ...}. Nunca lanza: los errores vuelven al modelo como datos."""
    if name not in _FUNCS:
        return {"ok": False, "error": f"Herramienta desconocida: {name}"}
    fn, allowed = _FUNCS[name]
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments or "{}")
        except ValueError:
            return {"ok": False, "error": "Argumentos no son JSON válido."}
    if not isinstance(arguments, dict):
        return {"ok": False, "error": "Argumentos inválidos."}
    # Modelos pequeños suelen inventar argumentos: se descartan (nunca llegan a la función) en vez de fallar.
    clean = {k: v for k, v in arguments.items() if k in allowed and v is not None}
    try:
        if "limit" in clean:
            clean["limit"] = int(clean["limit"])
        return {"ok": True, "data": fn(_scope_for(user), **clean)}
    except (McpError, ValueError, TypeError) as exc:
        return {"ok": False, "error": str(exc)}


def to_model_text(result: dict, name: str = "", room: int = MAX_RESULT_CHARS) -> str:
    if result.get("ok") and (text := brief(name, result["data"], room)) is not None:
        return text
    text = json.dumps(result, ensure_ascii=False, default=str)
    if len(text) > room:
        text = text[:room] + ' …[resultado truncado]"}'
    return text
