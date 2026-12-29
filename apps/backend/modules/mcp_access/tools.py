"""Herramientas de LECTURA expuestas por MCP. Reutilizan los servicios del dominio; no calculan nada
por su cuenta. Cada respuesta incluye procedencia/antigüedad y un aviso (plan 13.5)."""

from datetime import datetime, timedelta

from django.utils import timezone

from modules.accounts.models import InvestmentAccount
from modules.calculators.engine import CalcError
from modules.calculators.service import calculate, target_buy_price
from modules.fundamentals.screener import ScreenError, run_screen
from modules.imports.models import PositionSnapshot
from modules.intelligence.exposure import analyze as analyze_exposure
from modules.intelligence.fund_api import latest_compositions
from modules.intelligence.holdings import load_holdings
from modules.intelligence.risk_api import risk_report
from modules.intelligence.shocks import ShockError
from modules.intelligence.shocks_api import scenario_report
from modules.portfolio.dashboard import build_dashboard, cash_flows, report_dashboard
from modules.portfolio.documented import covered_pdf_trades
from modules.portfolio.fiscal import sales_for_year, year_summary
from modules.portfolio.models import CashEvent, Transaction
from modules.portfolio.results import stock_results
from modules.technical.api import _bars_for, _find_instrument, _freshness
from modules.technical.signals import SignalError, analyze
from modules.valuations.fair_value import plain

from .services import McpError, allowed_account_ids

MAX_TX = 200
MAX_SPAN_DAYS = 366
DISCLAIMER = (
    "Datos contables del usuario con precios de reportes u observaciones (no tiempo real). "
    "No es asesoría de inversión."
)


def _current_dashboard(cred):
    ids = allowed_account_ids(cred)
    accounts = list(InvestmentAccount.objects.filter(owner=cred.owner, id__in=ids))
    reports = PositionSnapshot.objects.filter(account__in=accounts, account__broker="GBM_USA").exists()
    if reports:
        if len(accounts) != 1 or accounts[0].broker != InvestmentAccount.Broker.GBM_USA:
            raise McpError(
                "La consulta combina cuentas con reportes GBM; autoriza una cuenta para consultar su fotografía."
            )
        report = report_dashboard(cred.owner, account_ids=ids)
        if report is None:
            raise McpError("No se puede identificar un reporte GBM único para la cuenta autorizada.")
        return report
    return build_dashboard(cred.owner, account_ids=ids)


def _ledger_cash_flows(cred) -> dict:
    """Dividendos, retenciones, depósitos y retiros del libro de las cuentas autorizadas, por moneda."""
    accounts = InvestmentAccount.objects.filter(owner=cred.owner, id__in=allowed_account_ids(cred))
    return {
        currency: {**flows, "from": flows["from"].date().isoformat(), "to": flows["to"].date().isoformat()}
        for currency, flows in cash_flows(accounts).items()
    }


def portfolio_summary(cred) -> dict:
    d = _current_dashboard(cred)
    return {
        "totals_by_currency": d["totals_by_currency"],
        "fx": d["fx"],
        "performance": d["performance"],
        "prices": d["prices"],
        "unpriced_positions": d["unpriced_positions"],
        "position_count": len(d["positions"]),
        "report": d.get("report"),
        # Aparte de los totales: cubre solo lo anexado al libro en esas fechas; no es un saldo de efectivo.
        "ledger_cash_flows": _ledger_cash_flows(cred),
        "disclaimer": (d["disclaimer"] + " No es asesoría de inversión.") if d.get("report") else DISCLAIMER,
    }


def list_positions(cred) -> dict:
    d = _current_dashboard(cred)
    return {"positions": d["positions"], "prices": d["prices"], "report": d.get("report"),
            "disclaimer": (d["disclaimer"] + " No es asesoría de inversión.") if d.get("report") else DISCLAIMER}  # fmt: skip


def portfolio_results(cred) -> dict:
    """Lo metido y lo ganado, en total y por emisora, frente al mismo dinero en el S&P 500."""
    ids = set(allowed_account_ids(cred))
    if ids != set(InvestmentAccount.objects.filter(owner=cred.owner).values_list("id", flat=True)):
        # El cálculo es de todo el libro: dar un total con cuentas que la credencial no ve sería filtrarlas.
        raise McpError("La ganancia por emisora junta todas tus cuentas; esta credencial no las tiene todas.")
    return {
        "by_currency": plain(stock_results(cred.owner)),
        "disclaimer": "Según el libro: ventas, dividendos netos y lo que se tiene al último precio guardado, con comisiones. "
        "No es ganancia fiscal. El índice supone el mismo dinero en las mismas fechas, sin comisiones y con dividendos "
        "reinvertidos; se compara con tu ganancia al cierre de ese mismo día (`compared`). No es asesoría de inversión.",
    }


def portfolio_exposure(cred) -> dict:
    """Peso por emisora, sector, clase y moneda de las cuentas autorizadas. Sin la política: es de toda la cartera."""
    loaded = load_holdings(cred.owner, account_ids=allowed_account_ids(cred))
    out = analyze_exposure(loaded["holdings"], None, latest_compositions(cred.owner))
    if not out["evaluable"]:
        return {**plain(out), "disclaimer_mcp": DISCLAIMER}
    keep = (
        "evaluable",
        "total_value_usd",
        "by_industry",
        "by_asset_class",
        "by_currency",
        "concentration",
        "excluded",
    )
    positions = [{k: p[k] for k in ("ticker", "asset_class", "value", "weight")} for p in out["positions"]]
    cash = any(not source["available"] for source in loaded["provenance"]["cash_reports"])
    return {
        **plain({k: out[k] for k in keep}),
        "positions": plain(positions),
        "cash_missing": cash,
        "warnings": out.get("warnings", []),
        "note": "weight es una fracción (0.25 = 25 %). Los sectores son una agrupación propia, no una clasificación oficial.",
        "disclaimer_mcp": DISCLAIMER,
    }


def _parse_day(raw: str | None, name: str, end_of_day: bool = False) -> datetime | None:
    """Fecha ISO 8601. Sin hora se interpreta en hora de México; un `end` sin hora incluye todo ese día."""
    if raw is None:
        return None
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        raise McpError(f"{name}: fecha ISO 8601 inválida.") from None
    if "T" in raw or " " in raw.strip():
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.get_current_timezone())
        return parsed
    day = parsed.replace(tzinfo=timezone.get_current_timezone())
    return day + timedelta(days=1) - timedelta(microseconds=1) if end_of_day else day


def _period(start: str | None, end: str | None, limit, default_days: int) -> tuple[datetime, datetime]:
    if not 1 <= int(limit) <= MAX_TX:
        raise McpError(f"limit debe estar entre 1 y {MAX_TX}.")
    now = timezone.now()
    end_dt = _parse_day(end, "end", end_of_day=True) or now
    start_dt = _parse_day(start, "start") or (end_dt - timedelta(days=default_days))
    if start_dt > end_dt:
        raise McpError("start no puede ser posterior a end.")
    if (end_dt - start_dt).days > MAX_SPAN_DAYS:
        raise McpError(f"El periodo no puede exceder {MAX_SPAN_DAYS} días.")
    return start_dt, end_dt


def get_transactions(cred, start: str | None = None, end: str | None = None, limit: int = 50) -> dict:
    start_dt, end_dt = _period(start, end, limit, 90)
    account_ids = allowed_account_ids(cred)
    qs = (
        Transaction.objects.filter(
            account_id__in=account_ids,
            status=Transaction.Status.CONFIRMED,
            executed_at__gte=start_dt,
            executed_at__lte=end_dt,
        )
        .exclude(origin__in=("OPENING", "SNAPSHOT"))
        .select_related("instrument", "account")
        .order_by("-executed_at", "-id")[: int(limit)]
    )
    transactions = [
        {
            "date": t.executed_at.isoformat(),
            "account": t.account.name,
            "instrument": t.instrument.name,
            "operation": t.operation,
            "quantity": format(t.quantity.normalize(), "f"),
            "price": format(t.price_per_unit.normalize(), "f"),
            "fees": format(t.fees.normalize(), "f"),
            "currency": t.currency,
            "origin": t.origin,
            "historical": False,
        }
        for t in qs
    ]
    for row, event in covered_pdf_trades(cred.owner, account_ids):
        at = datetime.fromisoformat(event["executed_at"])
        if not start_dt <= at <= end_dt:
            continue
        transactions.append(
            {"date": at.isoformat(), "account": row.batch.account.name, "instrument": event["ticker"],
             "operation": event["operation"], "quantity": event["quantity"], "price": event["price"],
             "fees": event["fees"], "currency": event["currency"], "origin": "PDF_COVERED",
             "historical": True, "time_inferred": event.get("time_inferred", False)}
        )  # fmt: skip
    transactions.sort(key=lambda item: datetime.fromisoformat(item["date"]), reverse=True)
    return {"period": {"start": start_dt.isoformat(), "end": end_dt.isoformat()},
            "transactions": transactions[: int(limit)],
            "disclaimer": "Operaciones documentadas; las históricas no se sumaron al libro. " + DISCLAIMER}  # fmt: skip


def get_cash_movements(cred, start: str | None = None, end: str | None = None, limit: int = 50) -> dict:
    """Dividendos, retenciones, depósitos y retiros del libro, uno por uno. No es un saldo de efectivo."""
    start_dt, end_dt = _period(start, end, limit, MAX_SPAN_DAYS)
    events = (
        CashEvent.objects.filter(
            account_id__in=allowed_account_ids(cred),
            status=Transaction.Status.CONFIRMED,
            occurred_at__gte=start_dt,
            occurred_at__lte=end_dt,
        )
        .select_related("instrument", "account")
        .order_by("-occurred_at", "-id")
    )
    total = events.count()
    return {
        "period": {"start": start_dt.isoformat(), "end": end_dt.isoformat()},
        "movements": [
            {
                "date": e.occurred_at.isoformat(),
                "account": e.account.name,
                "kind": e.kind,
                "instrument": e.instrument.name if e.instrument else None,
                "amount": format(e.signed_amount.normalize(), "f"),
                "currency": e.currency,
            }
            for e in events[: int(limit)]
        ],
        "total_in_period": total,
        "disclaimer": "Solo lo anexado al libro; no es un saldo de efectivo. " + DISCLAIMER,
    }


def tax_year_summary(cred, year: int) -> dict:
    """Ventas y dividendos de un ejercicio (año en hora de México), con sus pendientes. No calcula impuestos."""
    try:
        year = int(year)
    except (TypeError, ValueError):
        raise McpError("year debe ser un entero.") from None
    if not 2000 <= year <= timezone.localdate().year:
        raise McpError("year debe estar entre 2000 y el año en curso.")
    ids = allowed_account_ids(cred)
    summary = year_summary(cred.owner, year, account_ids=ids)
    sales = sales_for_year(cred.owner, year, account_ids=ids)
    return {
        **plain(summary),
        "sales": plain(sales[-MAX_TX:]),
        "sales_truncated": len(sales) > MAX_TX,
        "disclaimer_mcp": "Resumen contable preliminar; no es ganancia fiscal, impuesto ni asesoría.",
    }


CALC_ERRORS = (CalcError, TypeError, ValueError, KeyError, AttributeError, ArithmeticError)


def calculate_cagr(cred, mode: str, params: dict) -> dict:
    """Calculadoras de rendimiento. Solo cálculo sobre los parámetros dados: no lee la cartera."""
    try:
        return calculate(mode, params)
    except CALC_ERRORS as exc:
        raise McpError(
            str(exc) if isinstance(exc, CalcError) else "Parámetros con formato inválido."
        ) from None


def calculate_target_buy_price(cred, params: dict) -> dict:
    try:
        return target_buy_price(params)
    except CALC_ERRORS as exc:
        raise McpError(
            str(exc) if isinstance(exc, CalcError) else "Parámetros con formato inválido."
        ) from None


# ------------------------------------------------------------------------- análisis (solo lectura, sin efectos)
def portfolio_risk(cred, window_days: int = 365) -> dict:
    """Volatilidad, caída máxima y correlaciones históricas de las cuentas autorizadas."""
    try:
        window = int(window_days)
    except (TypeError, ValueError):
        raise McpError("window_days debe ser un entero.") from None
    try:
        out = risk_report(cred.owner, window, account_ids=allowed_account_ids(cred))
    except ValueError as exc:
        raise McpError(str(exc)) from None
    return {**out, "disclaimer_mcp": DISCLAIMER}


def simulate_portfolio(cred, scenario: dict) -> dict:
    """Shocks deterministas (no es una predicción) sobre las cuentas autorizadas. No modifica nada."""
    if not isinstance(scenario, dict):
        raise McpError("scenario debe ser un objeto con preset y/o shocks.")
    try:
        out = scenario_report(cred.owner, scenario, account_ids=allowed_account_ids(cred))
    except ShockError as exc:
        raise McpError(str(exc)) from None
    return {
        **out,
        "disclaimer_mcp": "Escenario hipotético con tus supuestos; no es una predicción ni asesoría de inversión.",
    }


def screen_undervalued_stocks(cred, params: dict | None = None) -> dict:
    """Screener por reglas explícitas sobre fundamentales cargados. NO guarda la corrida (solo lectura)."""
    try:
        res = run_screen(cred.owner, dict(params or {}))
    except ScreenError as exc:
        raise McpError(str(exc)) from None
    except (TypeError, ValueError, KeyError, AttributeError):
        raise McpError("Filtros con formato inválido.") from None
    res["rows"] = res.get("rows", res.get("results", []))[:50]  # acota el tamaño de la respuesta
    return {
        **plain(res),
        "disclaimer_mcp": "Filtro por reglas sobre datos cargados; no es una recomendación de compra.",
    }


def technical_analysis(cred, ticker: str, days: int = 300) -> dict:
    """Indicadores y señales auditables (con su regla y valores) de una emisora con historial guardado."""
    ticker = str(ticker or "").strip().upper()
    if not ticker or len(ticker) > 20:
        raise McpError("Indica un ticker.")
    try:
        days = int(days)
    except (TypeError, ValueError):
        raise McpError("days debe ser un entero.") from None
    if not 30 <= days <= 1000:
        raise McpError("days debe estar entre 30 y 1000.")
    ins = _find_instrument(ticker)
    if ins is None:
        raise McpError("Emisora no encontrada.")
    bars, provider = _bars_for(ins.id, days)
    if len(bars) < 2:
        return {
            "ticker": ticker,
            "evaluable": False,
            "note": "Sin historial guardado: ejecuta refresh_price_history.",
        }
    try:
        res = analyze(bars)
    except SignalError as exc:
        raise McpError(str(exc)) from None
    return plain({
        "ticker": ticker, "evaluable": True, "as_of": res["as_of"], "freshness": _freshness(bars, provider),
        "context": res["context"], "signals": res["signals"], "plan_suggestion": res["plan_suggestion"], "note": res["note"],
        "disclaimer_mcp": "Indicadores y eventos reproducibles sobre cierres diarios con retraso; no son predicciones ni recomendaciones.",
    })  # fmt: skip
