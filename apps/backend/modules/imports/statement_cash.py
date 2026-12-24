"""Efectivo del libro contra el que declara cada estado de cuenta mensual. Solo compara: no toca el libro.

Cada mes se mide por separado: se parte del efectivo con el que cerró el estado anterior y se le suman los movimientos
del libro de ese mes. Así una falta en marzo se ve en marzo y no arrastra una diferencia a los meses siguientes.
El efectivo inicial que imprime el propio estado solo se usa si falta el anterior: a veces no cuadra con aquel cierre,
porque aún no descuenta compras de fin de mes que liquidan después.
"""

import hashlib
import io
import re
from datetime import date, datetime, timedelta
from decimal import Decimal
from itertools import pairwise

from pypdf import PdfReader
from pypdf.errors import PyPdfError

from modules.accounts.models import InvestmentAccount
from modules.portfolio.models import CashEvent, Transaction

from .anchor import PERIOD
from .drivewealth_ledger import NY, SOURCE, _existing_references
from .models import ImportRow, StatementCash
from .services import ImportError_

ZERO = Decimal(0)
CENT = Decimal("0.01")
CURRENCY = "USD"
# El estado redondea cada operación a centavos y el libro no: con decenas de compras se separan unos centavos.
TOLERANCE = Decimal("0.05")
AMOUNT = r"(\(?-?\$?[\d,]+\.\d+\)?)"
LINES = {
    "deposits": re.compile(rf"^\s*Deposits\s+{AMOUNT}"),
    "dividends": re.compile(rf"^\s*Dividend & Interest\s+{AMOUNT}"),
    "withdrawals": re.compile(rf"^\s*Withdrawals\s+{AMOUNT}"),
}
CASH = re.compile(rf"^\s*Cash & Cash Equivalents\s+{AMOUNT}\s+{AMOUNT}")
PARTS = {
    "deposits": "Depósitos",
    "withdrawals": "Retiros",
    "dividends": "Dividendos",
    "trades": "Compras y ventas",
}


def _amount(text: str) -> Decimal:
    value = Decimal(re.sub(r"[^\d.]", "", text))
    return -value if "(" in text or "-" in text else value


def _next_month(day: date) -> date:
    return (day.replace(day=28) + timedelta(days=4)).replace(day=1)


def parse_cash(lines: list[str]) -> dict:
    """Periodo y efectivo de la primera página de un estado. Si falta un dato no se supone: se rechaza."""
    out = {}
    for line in lines:
        if "period" not in out and (found := PERIOD.search(line)):
            out["period"] = datetime.strptime(f"{found[1]} {found[2]}", "%B %Y").date()
        if "closing" not in out and (found := CASH.match(line)):
            out["opening"], out["closing"] = _amount(found[1]), _amount(found[2])
        for name, pattern in LINES.items():
            if name not in out and (found := pattern.match(line)):
                out[name] = _amount(found[1])
    if len(out) != 6:
        raise ImportError_("No es un estado de cuenta mensual con su resumen de efectivo legible.")
    return out


def read_cash(content: bytes) -> dict:
    try:
        text = PdfReader(io.BytesIO(content)).pages[0].extract_text(extraction_mode="layout") or ""
    except (PyPdfError, IndexError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise ImportError_("No se pudo leer el PDF.") from exc
    return parse_cash(text.splitlines())


def save_statements(account: InvestmentAccount, files: list[tuple[str, bytes]]) -> list[dict]:
    """Guarda el resumen de cada estado, uno por mes. Repetir un archivo no cambia nada."""
    if account.broker != InvestmentAccount.Broker.GBM_USA:
        raise ImportError_("Esto solo aplica a cuentas de GBM Trading USA.")
    out = []
    for name, content in files:
        try:
            data = read_cash(content)
        except ImportError_ as exc:
            out.append({"name": name, "result": "error", "error": str(exc)})
            continue
        sha = hashlib.sha256(content).hexdigest()
        period = data.pop("period")
        before = StatementCash.objects.filter(account=account, period=period).first()
        if before and all(getattr(before, k) == v for k, v in data.items()):
            result = "unchanged"
        else:
            result = "replaced" if before else "saved"
            StatementCash.objects.update_or_create(
                account=account, period=period, defaults={**data, "filename": name[:255], "file_sha256": sha}
            )
        out.append({"name": name, "result": result, "period": period.isoformat()})
    return out


def _book_flows(account) -> tuple[dict, dict, date | None]:
    """({mes: {parte: importe}}, {mes: movimientos estimados}, día del último saldo de apertura)."""
    flows: dict[date, dict] = {}
    estimated: dict[date, int] = {}
    opening = None

    def add(moment, part, amount):
        month = flows.setdefault(moment.astimezone(NY).date().replace(day=1), dict.fromkeys(PARTS, ZERO))
        month[part] += amount

    part_of = {"DEPOSIT": "deposits", "WITHDRAWAL": "withdrawals"}
    confirmed = {"account": account, "currency": CURRENCY, "status": Transaction.Status.CONFIRMED}
    for event in CashEvent.objects.filter(**confirmed):
        add(event.occurred_at, part_of.get(event.kind, "dividends"), event.signed_amount)
    for t in Transaction.objects.filter(**confirmed):
        day = t.executed_at.astimezone(NY).date()
        if t.origin == Transaction.Origin.OPENING:  # un saldo inicial no movió efectivo
            opening = max(opening or day, day)
            continue
        gross = t.quantity * t.price_per_unit
        add(t.executed_at, "trades", gross - t.fees if t.operation == "SELL" else -(gross + t.fees))
        if t.origin == Transaction.Origin.SNAPSHOT:
            month = day.replace(day=1)
            estimated[month] = estimated.get(month, 0) + 1
    return flows, estimated, opening


def _pending(account) -> dict:
    """{mes: operaciones leídas de los PDF que todavía no están en el libro}: explican su diferencia."""
    existing, seen, out = _existing_references(account), set(), {}
    waiting = (ImportRow.Status.DISCREPANCY, ImportRow.Status.VALID)
    for row in ImportRow.objects.filter(batch__account=account, batch__source=SOURCE, status__in=waiting):
        n = row.normalized or {}
        if n.get("kind") != "TRADE" or n["reference"] in existing or n["reference"] in seen:
            continue
        seen.add(n["reference"])
        month = out.setdefault(
            date.fromisoformat(n["trade_date"]).replace(day=1), {"count": 0, "tickers": set(), "amount": ZERO}
        )
        gross, fees = Decimal(n["quantity"]) * Decimal(n["price"]), Decimal(n["fees"])
        month["count"] += 1
        month["tickers"].add(n["ticker"])
        month["amount"] += gross - fees if n["operation"] == "SELL" else -(gross + fees)
    return out


def _awaited(account, tickers, period: date) -> str | None:
    """Mes cuyo estado hace falta para cargar esas operaciones, o None si no es eso lo que las detiene.

    Un movimiento estimado posterior junta las compras de este mes con las del suyo: solo se puede sustituir por las
    reales cuando se tienen todas."""
    months = []
    for ticker in tickers:
        later = Transaction.objects.filter(
            account=account,
            origin=Transaction.Origin.SNAPSHOT,
            status=Transaction.Status.CONFIRMED,
            instrument__identifiers__kind="TICKER",
            instrument__identifiers__value=ticker,
        ).order_by("executed_at")
        days = (t.executed_at.astimezone(NY).date().replace(day=1) for t in later)
        if (month := next((d for d in days if d > period), None)) is None:
            return None
        months.append(month)
    return max(months).isoformat() if months else None


def _text(value: Decimal) -> str:
    return str(value.quantize(CENT) + ZERO)  # + 0 evita «-0.00»


def compare_cash(account: InvestmentAccount) -> dict:
    statements = list(StatementCash.objects.filter(account=account))
    flows, estimated, opening = _book_flows(account)
    pending = _pending(account)
    closings = {_next_month(s.period): s.closing for s in statements}
    rows = []
    for s in statements:
        start = closings.get(s.period, s.opening)
        base = {
            "period": s.period.isoformat(),
            "opening": _text(start),
            "statement": _text(s.closing),
            "filename": s.filename,
        }
        if opening is not None and opening >= s.period:
            reason = f"Tu libro empieza con saldos de apertura del {opening:%d/%m/%Y}: no cubre este mes."
            rows.append({**base, "status": "not_evaluable", "reason": reason, "parts": []})
            continue
        book = flows.get(s.period, dict.fromkeys(PARTS, ZERO))
        declared = {"deposits": s.deposits, "withdrawals": s.withdrawals, "dividends": s.dividends}
        declared["trades"] = s.closing - start - sum(declared.values())
        closing = start + sum(book.values())
        parts = [
            {"name": PARTS[k], "statement": _text(declared[k]), "book": _text(book[k]),
             "difference": _text(book[k] - declared[k])}
            for k in PARTS if abs(book[k] - declared[k]) > TOLERANCE
        ]  # fmt: skip
        wait = pending.get(s.period)
        rows.append(
            {
                **base,
                "book": _text(closing),
                "difference": _text(closing - s.closing),
                # Dos errores que se compensan también cuentan: se mira cada parte, no solo el saldo final.
                "status": "difference" if parts or abs(closing - s.closing) > TOLERANCE else "ok",
                "parts": parts,
                "estimated": estimated.get(s.period, 0),
                "pending": wait
                and {
                    "count": wait["count"],
                    "tickers": sorted(wait["tickers"]),
                    "amount": _text(wait["amount"]),
                    "explains": abs(closing + wait["amount"] - s.closing) <= TOLERANCE,
                    "awaits": _awaited(account, wait["tickers"], s.period),
                },
            }
        )
    missing = []
    for newer, older in pairwise(statements):
        month = _next_month(older.period)
        while month < newer.period:
            missing.append(month.isoformat())
            month = _next_month(month)
    return {
        "currency": CURRENCY,
        "tolerance": str(TOLERANCE),
        "rows": rows,
        "missing": sorted(missing),
        "summary": {k: sum(r["status"] == k for r in rows) for k in ("ok", "difference", "not_evaluable")},
    }
