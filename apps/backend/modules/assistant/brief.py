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


def _results(d: dict) -> list[str]:
    out = []
    for cur, found in (d.get("by_currency") or {}).items():
        totals, money, rows = found["totals"], found.get("money") or {}, found["rows"]
        if money.get("invested"):
            guess = Decimal(money.get("unrecorded") or 0)
            part = (
                f" Incluye {money['unrecorded']} {cur} estimados, sin depósito registrado."
                if guess > 0
                else ""
            )
            out.append(f"Dinero metido (depósitos menos retiros): {money['invested']} {cur}.{part}")
        elif money.get("reason"):
            out.append(f"Dinero metido en {cur}: no disponible. {money['reason']}")
        if totals["total"] is None:
            why = [f"falta el precio de {', '.join(found['unpriced'])}"] if found["unpriced"] else []
            why += [f"{s['ticker']}: {s['reason']}" for s in found.get("splits") or []]
            out.append(f"Ganancia total en {cur}: no disponible; {'; '.join(why)}.")
        else:
            pct = f", {money['gain_pct']} % de lo metido" if money.get("gain_pct") else ""
            out.append(f"Ganancia o pérdida total: {totals['total']} {cur}{pct}.")
        out.append(
            f"- en ventas: {totals['realized']} {cur}\n- sin vender: {totals['unrealized'] or 'no disponible'} {cur}"
            f"\n- dividendos netos: {totals['dividends']} {cur}"
        )
        if totals.get("versus") is not None:
            ahead = sum(r["versus"] is not None and Decimal(r["versus"]) > 0 for r in rows)
            out.append(
                f"Frente al S&P 500, los dos al cierre del {_day(found['fund']['as_of'])}: tus acciones "
                f"{totals['compared']} {cur}; el mismo dinero en el índice, en las mismas fechas, {totals['index']} {cur}. "
                f"Diferencia: {totals['versus']} {cur}. Superan al S&P 500 {ahead} de {len(rows)} emisoras."
            )
        known = [r for r in rows if r["total"] is not None]
        if known:
            best, worst = known[0], known[-1]  # ya vienen de mayor a menor
            out.append(f"La que más ha dado: {best['ticker']}, {best['total']} {cur}. La que menos: {worst['ticker']}, {worst['total']} {cur}.")  # fmt: skip
        if found.get("price_at"):
            out.append(f"El precio más antiguo que se usó es del {_day(found['price_at'])}.")
        out.append("Por emisora, de mayor a menor (ganancia total, y frente al mismo dinero en el S&P 500):")
        for r in rows:
            total = f"{r['total']} {cur}" if r["total"] is not None else "sin precio"
            versus = ""
            if r.get("versus") is not None:
                gap = Decimal(r["versus"])
                versus = f"; {abs(gap)} {cur} {'menos' if gap < 0 else 'más'} que el S&P 500"
            out.append(
                f"- {r['ticker']}: {total}{versus}" + (" (con datos estimados)" if r["estimated"] else "")
            )
    return [*(out or ["El libro no tiene compras ni ventas."]), "No es ganancia fiscal."]


CLASSES = {"STOCK": "acciones", "ADR": "ADR", "ETF": "fondos", "CRYPTO": "cripto", "CASH": "efectivo"}


def _exposure(d: dict) -> list[str]:
    if not d.get("evaluable"):
        return ["No hay posiciones con precio: no se puede calcular la concentración."]

    def pct(weight):
        return f"{Decimal(str(weight)) * 100:.1f} %"

    out = [f"Valor total considerado: {_cents(d['total_value_usd'])} USD."]
    if d.get("cash_missing"):
        out.append("Falta el efectivo de alguna cuenta: los pesos no lo incluyen.")
    out.append("Por sector (agrupación propia):")
    out += [
        f"- {name}: {pct(g['weight'])} ({', '.join(g['tickers'])})" for name, g in d["by_industry"].items()
    ]
    out.append("Por clase: " + ", ".join(f"{CLASSES.get(k, k)} {pct(g['weight'])}" for k, g in d["by_asset_class"].items()) + ".")  # fmt: skip
    top = d["positions"][:5]
    out.append("Las que más pesan: " + ", ".join(f"{p['ticker']} {pct(p['weight'])}" for p in top) + ".")
    return out


_BUILDERS = {
    "portfolio_summary": _summary,
    "list_positions": _positions,
    "portfolio_results": _results,
    "portfolio_exposure": _exposure,
    "get_transactions": _transactions,
}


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
