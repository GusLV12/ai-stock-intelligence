"""Texto corto que recibe el modelo en lugar del JSON completo de cada herramienta.

Un modelo local tiene poco contexto: con 21 posiciones el JSON no cabía, Ollama recortaba el principio (las reglas) y la
respuesta salía en otro idioma. Aquí cada importe lleva su moneda y los conteos ya vienen hechos. No calcula valores."""

import re
from collections import Counter
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation

from django.utils import timezone

MAX_ROWS, RECENT = 200, 15  # filas que se piden; filas que se detallan
OPERATIONS = {"BUY": "compra", "SELL": "venta"}
MONTHS = [
    "enero",
    "febrero",
    "marzo",
    "abril",
    "mayo",
    "junio",
    "julio",
    "agosto",
    "septiembre",
    "octubre",
    "noviembre",
    "diciembre",
]
MONTH_RE = re.compile(rf"\b({'|'.join(MONTHS)})\b", re.IGNORECASE)
LAST_RE = re.compile(r"[uú]ltim[oa]s?\s+(\d{1,3})?\s*(d[ií]as?|semanas?|mes(?:es)?|años?)", re.IGNORECASE)
YEAR_RE = re.compile(r"(?<!\d)(20\d{2})(?!\d)")
EXPLICIT_RE = re.compile(r"\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}")


def _day(value) -> str:
    try:
        parsed = datetime.fromisoformat(str(value))
    except ValueError:
        return str(value)
    return (timezone.localtime(parsed) if parsed.tzinfo else parsed).date().isoformat()


def _cents(value) -> str:
    try:
        return format(Decimal(str(value)).quantize(Decimal("0.01")), "f")
    except InvalidOperation:
        return str(value)


def _prices(prices: dict | None) -> str | None:
    if not prices or not prices.get("oldest_at"):
        return None
    sources = ", ".join(prices.get("providers") or [])
    return f"Precios de {sources}, del {_day(prices['oldest_at'])} al {_day(prices['newest_at'])}; no son en tiempo real."


def _summary(d: dict) -> list[str]:
    out = [f"Posiciones abiertas: {d.get('position_count')}."]
    for cur, t in (d.get("totals_by_currency") or {}).items():
        out.append(f"Totales en {cur}:")
        for key, label in (
            ("total_value", "valor total del portafolio"),
            ("market_value", "valor de las acciones"),
            ("cash", "efectivo disponible (saldo)"),
            ("cost_basis", "costo"),
            ("unrealized_pnl", "ganancia o pérdida no realizada"),
            ("realized_pnl", "ganancia o pérdida realizada"),
        ):
            value = t.get(key)
            out.append(f"- {label}: {f'{value} {cur}' if value is not None else 'no disponible'}")
        if t.get("unrealized_pct") is not None:
            out.append(f"- variación no realizada sobre el costo: {t['unrealized_pct']} %")
    fx = d.get("fx") or {}
    if fx.get("total_value_mxn"):
        out.append(
            f"Equivalente del valor total: {fx['total_value_mxn']} MXN, con tipo de cambio {fx.get('rate')} "
            f"({fx.get('provider')}, {_day(fx.get('observed_at'))})."
        )
    for cur, p in (d.get("performance") or {}).items():
        if p.get("xirr_pct") is not None:
            out.append(f"Rendimiento anual (XIRR) en {cur}: {p['xirr_pct']} %")
        else:
            out.append(f"Rendimiento anual en {cur}: no evaluable. {p.get('reason') or ''}".strip())
    for cur, f in (d.get("ledger_cash_flows") or {}).items():
        out.append(
            f"Historial de entradas y salidas del {f['from']} al {f['to']} (no es el efectivo disponible; no lo sumes): depósitos "
            f"{f['deposits']} {cur}, retiros {f['withdrawals']} {cur}, dividendos {f['dividends']} {cur}, retenciones "
            f"{f['withholdings']} {cur}, dividendos netos {f['net_dividends']} {cur}."
        )
        if f.get("by_issuer"):
            out.append("Dividendos netos por emisora: " + ", ".join(f"{i['ticker']} {i['net']} {cur}" for i in f["by_issuer"]))  # fmt: skip
    return out


def _positions(d: dict) -> list[str]:
    def value(p):
        return Decimal(str(p["market_value"])) if p.get("market_value") is not None else Decimal(-1)

    rows = sorted(d.get("positions") or [], key=value, reverse=True)
    out = [f"Posiciones abiertas: {len(rows)}, de mayor a menor valor."]
    if rows and value(rows[0]) >= 0 and len({p["currency"] for p in rows}) == 1:
        top = rows[0]
        out.append(
            f"La mayor es {top['ticker']}: {top['market_value']} {top['currency']}, {top.get('weight_pct')} %."
        )
    for p in rows:
        cur = p["currency"]
        if p.get("market_value") is None:
            out.append(
                f"- {p['ticker']}: {p['quantity']} títulos, costo {p.get('cost_basis')} {cur}, sin precio"
            )
            continue
        out.append(
            f"- {p['ticker']}: valor {p['market_value']} {cur}, peso {p.get('weight_pct')} %, {p['quantity']} títulos, "
            f"precio {p.get('market_price')} {cur}, ganancia {p.get('unrealized_pnl')} {cur} ({p.get('unrealized_pct')} %)"
        )
    return out


def _merged(rows: list[dict]) -> list[dict]:
    """Una orden ejecutada en partes (mismo día, emisora y precio) va en un renglón: el modelo omitía las fracciones."""
    out = {}
    for t in rows:
        key = (
            _day(t["date"]),
            t["operation"],
            t["instrument"],
            t["price"],
            t["currency"],
            bool(t.get("historical")),
        )
        if key in out:
            for field in ("quantity", "fees"):
                out[key][field] = format(Decimal(out[key][field]) + Decimal(t[field]), "f")
            out[key]["parts"] += 1
        else:
            out[key] = {**t, "parts": 1}
    return list(out.values())


def _transactions(d: dict) -> list[str]:
    rows = d.get("transactions") or []
    period = d.get("period") or {}
    head = f"Periodo del {_day(period.get('start'))} al {_day(period.get('end'))}: "
    if not rows:
        return [head + "no hay operaciones registradas de lo que se pregunta."]
    buys = sum(t["operation"] == "BUY" for t in rows)
    count = f"{len(rows)} operaciones: {buys} compras y {len(rows) - buys} ventas."
    out = [head + (count if len(rows) < MAX_ROWS else "al menos " + count)]
    for operation, label in (("BUY", "Compras"), ("SELL", "Ventas")):
        by_issuer = Counter(t["instrument"] for t in rows if t["operation"] == operation)
        if by_issuer:
            out.append(
                f"{label} por emisora: " + ", ".join(f"{k} {n}" for k, n in by_issuer.most_common()) + "."
            )
    if any(t.get("historical") for t in rows):
        out.append("Las marcadas como históricas no se suman a las posiciones.")
    orders = _merged(rows)
    out.append(f"Detalle de las {RECENT} más recientes:" if len(orders) > RECENT else "Detalle:")
    for t in orders[:RECENT]:
        out.append(
            f"- {_day(t['date'])} {OPERATIONS.get(t['operation'], t['operation'])} {t['instrument']}: {t['quantity']} "
            f"títulos a {t['price']} {t['currency']}, comisión {_cents(t['fees'])} {t['currency']}"
            + (f" (en {t['parts']} partes)" if t["parts"] > 1 else "")
            + (" (histórica)" if t.get("historical") else "")
        )
    return out


_BUILDERS = {"portfolio_summary": _summary, "list_positions": _positions, "get_transactions": _transactions}


def brief(name: str, data: dict, room: int) -> str | None:
    """Texto de la herramienta en `room` caracteres como máximo, o None si no tiene formato corto."""
    build = _BUILDERS.get(name)
    if build is None:
        return None
    lines = build(data)
    if tail := _prices(data.get("prices")):
        lines.insert(1, tail)
    if (report := data.get("report")) and report.get("as_of"):
        lines.insert(
            1, f"Según el reporte de GBM del {_day(report['as_of'])}; no incluye movimientos posteriores."
        )
    kept, size = [], 0
    for line in lines:
        if size + len(line) + 1 > room - 80:
            kept.append(f"(Lista incompleta: faltan {len(lines) - len(kept)} renglones.)")
            break
        kept.append(line)
        size += len(line) + 1
    return "\n".join(kept)


def only_asked(question: str, data: dict) -> dict:
    """Si la pregunta es solo sobre ventas (o solo sobre compras), deja solo esas: el detalle no cabe entero."""
    sells = re.search(r"\bvend[ií]|\bventas?\b", question, re.IGNORECASE)
    buys = re.search(r"\bcompr[eéoa]", question, re.IGNORECASE)
    if bool(sells) == bool(buys):
        return data
    wanted = "SELL" if sells else "BUY"
    return {**data, "transactions": [t for t in data.get("transactions") or [] if t["operation"] == wanted]}


def _back(today: date, count: int, unit: str) -> date:
    if unit.startswith("d"):
        return today - timedelta(days=count)
    if unit.startswith("s"):
        return today - timedelta(weeks=count)
    months = count * (12 if unit.startswith("a") else 1)
    year, month = divmod(today.year * 12 + today.month - 1 - months, 12)
    first = date(year, month + 1, 1)
    last = (date(year + (month == 11), (month + 1) % 12 + 1, 1) - timedelta(days=1)).day
    return first.replace(day=min(today.day, last))


def transaction_args(question: str, args: dict, today: date | None = None) -> dict:
    """El periodo sale de la pregunta: los modelos pequeños se equivocan al calcular fechas. Las del modelo solo valen si
    la pregunta trae una fecha o más de un mes."""
    today = today or timezone.localdate()
    out = {"limit": MAX_ROWS}
    months = [MONTHS.index(m.lower()) + 1 for m in MONTH_RE.findall(question)]
    if len(months) == 1 and not EXPLICIT_RE.search(question):
        named = YEAR_RE.search(question)
        year = (
            int(named[1]) if named else today.year - (months[0] > today.month)
        )  # el más reciente ya empezado
        last = (date(year + months[0] // 12, months[0] % 12 + 1, 1) - timedelta(days=1)).day
        return {**out, "start": f"{year}-{months[0]:02d}-01", "end": f"{year}-{months[0]:02d}-{last}"}
    if months or EXPLICIT_RE.search(question):
        return {**out, **{k: v for k, v in args.items() if k in ("start", "end")}}
    if m := LAST_RE.search(question):
        out["start"] = _back(today, int(m[1] or 1), m[2].lower()).isoformat()
    elif m := YEAR_RE.search(question):
        out.update(start=f"{m[1]}-01-01", end=f"{m[1]}-12-31")
    elif re.search(r"este año", question, re.IGNORECASE):
        out["start"] = f"{today.year}-01-01"
    elif re.search(r"este mes", question, re.IGNORECASE):
        out["start"] = today.replace(day=1).isoformat()
    return out
