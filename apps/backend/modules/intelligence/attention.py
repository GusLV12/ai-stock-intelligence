"""«Qué revisar hoy»: reúne lo que otras pantallas ya calculan y que merece una mirada. Solo lee; no guarda ni consulta
proveedores, y no dice qué comprar o vender.

* alertas de precio o señal cumplidas en los últimos 7 días, o que se cumplen con lo guardado;
* límites superados de la política de inversión;
* la política, si ya pasó el plazo que el usuario puso para revisarla;
* las conclusiones por emisora que el usuario pidió volver a ver;
* emisoras que cambiaron 5 % o más en su última sesión;
* títulos que no coinciden entre el último reporte de GBM y el libro, si el libro no tiene movimientos posteriores;
* el 10 % de los dividendos extranjeros que vence en los próximos 10 días;
* en la segunda mitad de diciembre, las pérdidas sin vender que podrían restarse de las ganancias del año;
* los ejercicios marcados como declarados cuyas cifras cambiaron;
* en abril, el ejercicio anterior si no está marcado como declarado.
"""

from datetime import timedelta
from decimal import Decimal

from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView

from modules.accounts.models import InvestmentAccount
from modules.imports.models import PositionSnapshot
from modules.imports.snapshots import QTY_TOLERANCE, reconcile
from modules.instruments.models import InstrumentIdentifier
from modules.portfolio.dashboard import build_dashboard, report_dashboard
from modules.portfolio.dividend_tax import dividend_tax
from modules.portfolio.fiscal import MX, ZERO
from modules.portfolio.models import Transaction
from modules.portfolio.tax_years import changed_years, undeclared_year
from modules.portfolio.year_end import year_end
from modules.technical.alerts import _check, describe
from modules.technical.models import PriceAlert
from modules.valuations.fair_value import plain

from .api import policy_exposure
from .decision import pending_reviews
from .models import active_policy
from .performance import _months_before

ALERT_DAYS = 7
MOVE_PCT = Decimal(5)
MOVE_DAYS = 4  # la última sesión de un puente largo; un precio más viejo ya no es noticia
TAX_DAYS = 10
YEAR_END_FROM = 15  # de diciembre


def _alerts(user, now) -> list[dict]:
    out = []
    mine = PriceAlert.objects.filter(user=user).select_related("instrument")
    for alert in mine.filter(triggered_at__gte=now - timedelta(days=ALERT_DAYS)).order_by("-triggered_at"):
        out.append((alert, alert.triggered_at))
    for alert in mine.filter(active=True, triggered_at__isnull=True):
        if detail := _check(alert):
            alert.triggered_detail = detail  # solo en memoria: marcarla como cumplida es cosa de Técnico
            out.append((alert, None))
    items = []
    for alert, at in out:
        title, text = describe(alert)
        items.append({"kind": "alert", "id": alert.id, "title": title, "text": text, "triggered_at": at})
    return items


def _breaches(user) -> list[dict]:
    result = policy_exposure(user)[2]
    return [
        {"kind": "policy", **{k: b[k] for k in ("type", "subject", "weight_pct", "limit_pct")}}
        for b in result.get("breaches", [])
    ]


def _policy_review(user, today) -> list[dict]:
    """Guardar otra versión de la política cuenta como haberla revisado."""
    policy = active_policy(user)
    if policy is None or not policy.review_months:
        return []
    since = policy.created_at.astimezone(MX).date()
    if _months_before(today, policy.review_months) < since:
        return []
    return [{"kind": "policy_review", "since": since, "months": policy.review_months}]


def _decision_reviews(user, today) -> list[dict]:
    found = pending_reviews(user, today)
    tickers = dict(
        InstrumentIdentifier.objects.filter(kind="TICKER", instrument__in=[n.instrument_id for n in found])
        .order_by("-id")
        .values_list("instrument_id", "value")
    )
    return [
        {
            "kind": "decision_review",
            "id": n.id,
            "ticker": tickers[n.instrument_id],
            "conclusion": n.conclusion,
            "note": n.note,
            "since": n.created_at.astimezone(MX).date(),
        }
        for n in found
        if n.instrument_id in tickers
    ]


def _moves(user, today) -> list[dict]:
    data = report_dashboard(user) or build_dashboard(user)
    items = []
    for row in data["positions"]:
        session = data["totals_by_currency"][row["currency"]].get("day")
        if row["day_change_pct"] is None or not session or (today - session["date"]).days > MOVE_DAYS:
            continue
        pct = Decimal(row["day_change_pct"])
        if abs(pct) >= MOVE_PCT:
            items.append(
                {
                    "kind": "move",
                    "ticker": row["ticker"],
                    "pct": pct,
                    "change": Decimal(row["day_change"]),
                    "currency": row["currency"],
                    "date": session["date"],
                }
            )
    return sorted(items, key=lambda i: (-abs(i["pct"]), i["ticker"]))


def _differences(user) -> list[dict]:
    items = []
    for account in InvestmentAccount.objects.filter(owner=user, broker=InvestmentAccount.Broker.GBM_USA):
        reports = PositionSnapshot.objects.filter(account=account).order_by("-as_of", "-id")
        report = reports.first()
        # Con dos reportes de la misma hora no se sabe cuál manda.
        if report is None or reports.filter(as_of=report.as_of).count() != 1:
            continue
        book = Transaction.objects.filter(account=account, status=Transaction.Status.CONFIRMED)
        if not book.exists():
            continue
        later = set(
            book.filter(executed_at__gt=report.as_of, instrument__identifiers__kind="TICKER").values_list(
                "instrument__identifiers__value", flat=True
            )
        )
        rows = [
            {"ticker": r["ticker"], "quantity_diff": r["quantity_diff"]}
            for r in reconcile(report)
            if abs(r["quantity_diff"]) > QTY_TOLERANCE and r["ticker"] not in later
        ]
        if rows:
            rows.sort(key=lambda r: r["ticker"])
            items.append({"kind": "difference", "account": account.id, "as_of": report.as_of, "rows": rows})
    return items


def _dividend_tax(user, today) -> list[dict]:
    if not 17 - TAX_DAYS <= today.day <= 17:  # la fecha límite siempre es el día 17
        return []
    found = dividend_tax(user, today)["next"]
    if not found or (found["due"] - today).days > TAX_DAYS or found["tax_mxn"] == ZERO:
        return []
    return [{"kind": "dividend_tax", **{k: found[k] for k in ("month", "due", "tax_mxn")}}]


def _year_end(user, today) -> list[dict]:
    if today.month != 12 or today.day < YEAR_END_FROM:
        return []
    found = year_end(user, today)
    gained, losing = found["sold"]["shares_mxn"], found["losing"]
    if not gained or gained <= 0 or not losing["count"]:
        return []
    return [
        {
            "kind": "year_end",
            "year": today.year,
            "gained_mxn": gained,
            "losses_mxn": losing["losses_mxn"],
            "count": losing["count"],
        }
    ]


def _declared_years(user, today) -> list[dict]:
    items = [{"kind": "tax_year_changed", "year": r["year"]} for r in changed_years(user, today)]
    # La declaración anual de personas físicas se presenta en abril.
    if today.month == 4 and (year := undeclared_year(user, today)):
        items.append({"kind": "tax_return", "year": year})
    return items


def attention(user, now=None) -> dict:
    now = now or timezone.now()
    today = now.astimezone(MX).date()
    return {
        "items": [
            *_alerts(user, now),
            *_breaches(user),
            *_policy_review(user, today),
            *_decision_reviews(user, today),
            *_moves(user, today),
            *_differences(user),
            *_dividend_tax(user, today),
            *_year_end(user, today),
            *_declared_years(user, today),
        ],
        "move_pct": MOVE_PCT,
    }


class AttentionView(APIView):
    def get(self, request):
        return Response(plain(attention(request.user)))
