import csv
import os
from datetime import datetime, timedelta
from decimal import Decimal

from django.db.models import Sum
from django.http import HttpResponse
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.exceptions import NotFound
from rest_framework.response import Response
from rest_framework.views import APIView

from modules.accounts.models import InvestmentAccount
from modules.core.requests import as_id
from modules.instruments.models import Instrument, InstrumentIdentifier
from modules.pricing.models import PriceIndex
from modules.pricing.providers import BanxicoFixProvider, ProviderError, reserve_provider
from modules.pricing.services import record_fx

from .accountant_export import build_accountant_xlsx
from .average_cost import average_cost_year
from .dividend_tax import dividend_tax
from .documented import covered_pdf_trades
from .fiscal import CENT, FIX_MAX_GAP, FixRates, needed_fix_dates, sales_for_year, year_summary
from .models import CashEvent, LotDisposal, StockSplit, TaxLot, Transaction
from .services import LedgerError, get_position, record_buy, record_sell
from .tax_export import build_xlsx


class TransactionSerializer(serializers.ModelSerializer):
    class Meta:
        model = Transaction
        fields = [
            "id", "account", "instrument", "operation", "quantity", "price_per_unit", "fees",
            "currency", "executed_at", "settled_at", "broker_reference", "status", "origin", "created_at",
        ]  # fmt: skip
        read_only_fields = ["id", "status", "origin", "created_at", "settled_at"]
        extra_kwargs = {"currency": {"required": False}}

    def validate_account(self, account):
        if account.owner_id != self.context["request"].user.id:
            raise serializers.ValidationError("Cuenta no encontrada.")
        return account

    def validate(self, attrs):
        if attrs["quantity"] <= 0:
            raise serializers.ValidationError({"quantity": "Debe ser mayor que cero."})
        return attrs


class TransactionsView(APIView):
    def get(self, request):
        qs = Transaction.objects.filter(account__owner=request.user).order_by("-executed_at", "-id")
        if account := as_id(request.query_params.get("account"), "account"):
            qs = qs.filter(account_id=account)
        return Response(TransactionSerializer(qs, many=True, context={"request": request}).data)

    def post(self, request):
        ser = TransactionSerializer(data=request.data, context={"request": request})
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        fn = record_buy if d["operation"] == Transaction.Operation.BUY else record_sell
        try:
            tx = fn(
                account=d["account"],
                instrument=d["instrument"],
                quantity=d["quantity"],
                price=d["price_per_unit"],
                fees=d.get("fees", Decimal(0)),
                currency=d.get("currency"),
                executed_at=d["executed_at"],
                broker_reference=d.get("broker_reference", ""),
            )
        except LedgerError as exc:
            raise serializers.ValidationError({"detail": str(exc)}) from exc
        return Response(
            TransactionSerializer(tx, context={"request": request}).data, status=status.HTTP_201_CREATED
        )


def _n(value):
    """Decimal legible: sin ceros de relleno ni notación científica."""
    return format(value.normalize(), "f") if value != 0 else "0"


class MovementsView(APIView):
    """Historial unificado: compras, ventas, dividendos, retenciones y depósitos. Solo lectura.
    Filtros: account, type (BUY, SELL, DIVIDEND, WITHHOLDING, DEPOSIT, WITHDRAWAL), ticker, limit, offset."""

    TYPES = {"BUY", "SELL", "OPENING", "DIVIDEND", "WITHHOLDING", "DEPOSIT", "WITHDRAWAL", "SPLIT"}

    def get(self, request):
        params = request.query_params
        account = params.get("account")
        if account and (
            not account.isdecimal()
            or not InvestmentAccount.objects.filter(owner=request.user, pk=int(account)).exists()
        ):
            raise NotFound("Cuenta no encontrada.")
        kind = (params.get("type") or "").upper()
        if kind and kind not in self.TYPES:
            raise serializers.ValidationError({"type": "Tipo desconocido."})
        ticker = (params.get("ticker") or "").strip().upper()
        try:
            limit = min(max(int(params.get("limit", 200)), 1), 1000)
            offset = max(int(params.get("offset", 0)), 0)
        except ValueError as exc:
            raise serializers.ValidationError({"limit": "Debe ser un número."}) from exc

        txs = Transaction.objects.filter(account__owner=request.user)
        cash = CashEvent.objects.filter(account__owner=request.user)
        splits = StockSplit.objects.filter(account__owner=request.user)
        if account:
            txs, cash = txs.filter(account_id=account), cash.filter(account_id=account)
            splits = splits.filter(account_id=account)
        if ticker:
            ids = InstrumentIdentifier.objects.filter(kind="TICKER", value__iexact=ticker).values(
                "instrument_id"
            )
            txs, cash = txs.filter(instrument_id__in=ids), cash.filter(instrument_id__in=ids)
            splits = splits.filter(instrument_id__in=ids)
        if kind and kind != "SPLIT":
            splits = splits.none()
        if kind == "SPLIT":
            txs, cash = txs.none(), cash.none()
        elif kind in ("BUY", "SELL"):
            txs, cash = txs.filter(operation=kind).exclude(origin="OPENING"), cash.none()
        elif kind == "OPENING":
            txs, cash = txs.filter(origin="OPENING"), cash.none()
        elif kind:
            txs, cash = txs.none(), cash.filter(kind=kind)

        tickers = dict(
            InstrumentIdentifier.objects.filter(kind="TICKER")
            .order_by("-id")
            .values_list("instrument_id", "value")
        )
        names = dict(Instrument.objects.values_list("id", "name"))
        rows = []
        for t in txs:
            gross = t.quantity * t.price_per_unit
            rows.append(
                {
                    "id": f"T{t.id}", "type": "OPENING" if t.origin == "OPENING" else t.operation, "account": t.account_id,
                    "ticker": tickers.get(t.instrument_id), "instrument_name": names.get(t.instrument_id),
                    "date": t.executed_at, "quantity": _n(t.quantity), "price": _n(t.price_per_unit),
                    "fees": _n(t.fees),
                    "amount": None if t.origin == "OPENING" else _n(-(gross + t.fees) if t.operation == "BUY" else gross - t.fees),
                    "currency": t.currency, "origin": t.origin, "estimated": t.origin == "SNAPSHOT",
                    "status": t.status, "reference": t.broker_reference,
                }
            )  # fmt: skip
        if not kind or kind in ("BUY", "SELL"):
            account_ids = [int(account)] if account else None
            for row, event in covered_pdf_trades(request.user, account_ids):
                if kind and event["operation"] != kind:
                    continue
                if ticker and str(event["ticker"]).upper() != ticker:
                    continue
                rows.append(
                    {
                        "id": f"P{row.id}", "type": event["operation"], "account": row.batch.account_id,
                        "ticker": event["ticker"], "instrument_name": event["ticker"],
                        "date": datetime.fromisoformat(event["executed_at"]), "quantity": event["quantity"],
                        "price": event["price"], "fees": event["fees"], "amount": None,
                        "currency": event["currency"], "origin": "PDF_COVERED", "estimated": False,
                        "historical": True, "time_inferred": event.get("time_inferred", False),
                        "status": "COVERED", "reference": "",
                    }
                )  # fmt: skip
        for e in cash:
            rows.append(
                {
                    "id": f"C{e.id}", "type": e.kind, "account": e.account_id,
                    "ticker": tickers.get(e.instrument_id), "instrument_name": names.get(e.instrument_id),
                    "date": e.occurred_at, "quantity": None, "price": None, "fees": None,
                    "amount": _n(e.signed_amount), "currency": e.currency, "origin": e.origin,
                    "estimated": False, "status": e.status, "reference": e.broker_reference,
                }
            )  # fmt: skip
        for sp in splits:
            rows.append(
                {
                    "id": f"S{sp.id}", "type": "SPLIT", "account": sp.account_id,
                    "ticker": tickers.get(sp.instrument_id), "instrument_name": names.get(sp.instrument_id),
                    "date": sp.effective_at, "quantity": _n(sp.ratio), "price": None, "fees": None,
                    "amount": None, "currency": None, "origin": "MANUAL", "estimated": False,
                    "status": sp.status, "reference": "",
                }
            )  # fmt: skip
        rows.sort(key=lambda r: (r["date"], r["id"]), reverse=True)
        page = rows[offset : offset + limit]
        rates = FixRates()
        for row in page:
            # Referencia en pesos: el FIX de Banxico de ese día, no el tipo de cambio que aplicó el broker.
            day, rate = rates.find(row["currency"], row["date"]) or (None, None)
            row["fx_rate"], row["fx_date"] = rate and _n(rate), day
            known = rate and row["amount"] is not None
            row["amount_mxn"] = str((Decimal(row["amount"]) * rate).quantize(CENT)) if known else None
        return Response({"count": len(rows), "results": page})


def _positions_for(user, account_id=None, account_ids=None):
    """account_ids (opcional) restringe a un conjunto de cuentas; vacío = ninguna."""
    pairs = TaxLot.objects.filter(account__owner=user)
    if account_id:
        pairs = pairs.filter(account_id=account_id)
    if account_ids is not None:
        pairs = pairs.filter(account_id__in=list(account_ids))
    # El orden predeterminado de TaxLot añade columnas al SELECT DISTINCT y
    # repetiría una posición por cada lote de la misma emisora.
    pairs = pairs.order_by().values_list("account_id", "instrument_id").distinct()
    accounts = {a.id: a for a in InvestmentAccount.objects.filter(owner=user)}
    instruments = {i.id: i for i in Instrument.objects.all()}
    rows = []
    for acc_id, ins_id in pairs:
        pos = get_position(accounts[acc_id], instruments[ins_id])
        rows.append(
            {
                "account": acc_id,
                "instrument": ins_id,
                "instrument_name": instruments[ins_id].name,
                "currency": instruments[ins_id].currency,
                "quantity": pos.quantity,
                "cost_basis": pos.cost_basis,
                "average_cost": pos.average_cost,
                "realized_pnl": pos.realized_pnl,
            }
        )
    return rows


class PositionsView(APIView):
    def get(self, request):
        rows = _positions_for(request.user, as_id(request.query_params.get("account"), "account"))
        return Response(_stringify(rows))


class SummaryView(APIView):
    """Resumen contable por moneda. Aún sin precios de mercado: no hay P&L no realizado."""

    def get(self, request):
        totals: dict[str, dict[str, Decimal]] = {}
        for r in _positions_for(request.user, as_id(request.query_params.get("account"), "account")):
            t = totals.setdefault(r["currency"], {"cost_basis": Decimal(0), "realized_pnl": Decimal(0)})
            t["cost_basis"] += r["cost_basis"]
            t["realized_pnl"] += r["realized_pnl"]
        return Response(
            {
                "by_currency": {c: {k: str(v) for k, v in t.items()} for c, t in totals.items()},
                "note": "Resultado contable en la moneda original; sin precios de mercado ni capa fiscal.",
            }
        )


class SalesView(APIView):
    """Historial de ventas con costo asignado y ganancia contable realizada."""

    def get(self, request):
        sales = Transaction.objects.filter(
            account__owner=request.user,
            operation=Transaction.Operation.SELL,
            status=Transaction.Status.CONFIRMED,
        ).order_by("-executed_at", "-id")
        out = []
        for s in sales:
            agg = LotDisposal.objects.filter(sale=s).aggregate(c=Sum("cost_basis"), n=Sum("net_proceeds"))
            cost, net = agg["c"] or Decimal(0), agg["n"] or Decimal(0)
            out.append(
                {
                    "id": s.id,
                    "account": s.account_id,
                    "instrument": s.instrument_id,
                    "executed_at": s.executed_at,
                    "quantity": str(s.quantity),
                    "price_per_unit": str(s.price_per_unit),
                    "fees": str(s.fees),
                    "currency": s.currency,
                    "cost_basis": str(cost),
                    "net_proceeds": str(net),
                    "realized_pnl_book": str(net - cost),
                    "tax_status": "fiscal_pendiente",
                }
            )
        return Response(out)


class TaxYearSummaryView(APIView):
    def get(self, request, year):
        return Response(year_summary(request.user, year, _tax_account(request)))


class TaxYearSalesView(APIView):
    def get(self, request, year):
        return Response(_stringify(sales_for_year(request.user, year, _tax_account(request))))


class TaxYearFxView(APIView):
    """Descarga de Banxico los tipos de cambio que le faltan al ejercicio. Solo se envían fechas."""

    def post(self, request, year):
        days = needed_fix_dates(request.user, year, _tax_account(request))
        if not days:
            return Response({"saved": 0, "missing": 0, "reason": None})
        token = os.getenv("BANXICO_TOKEN", "").strip()
        if not token:
            return Response({"saved": 0, "missing": len(days), "reason": "Falta configurar BANXICO_TOKEN."})
        try:
            reserve_provider("BANXICO_FIX")
            rows = BanxicoFixProvider(token).fetch_fix_range(days[0] - timedelta(days=FIX_MAX_GAP), days[-1])
        except ProviderError as exc:
            return Response({"saved": 0, "missing": len(days), "reason": str(exc)})
        saved = sum(record_fx("USD", "MXN", rate, "BANXICO_FIX", observed)[1] for rate, observed in rows)
        return Response(
            {
                "saved": saved,
                "missing": len(needed_fix_dates(request.user, year, _tax_account(request))),
                "reason": None,
            }
        )


def fetch_banxico(days, months) -> str | None:
    """Guarda el FIX y el INPC entre el primero y el último pedidos. Devuelve el motivo si no se pudo."""
    if not (days or months):
        return None
    token = os.getenv("BANXICO_TOKEN", "").strip()
    if not token:
        return "Falta configurar BANXICO_TOKEN."
    try:
        banxico = BanxicoFixProvider(token)
        if days:
            reserve_provider("BANXICO_FIX")
            for rate, observed in banxico.fetch_fix_range(days[0], days[-1]):
                record_fx("USD", "MXN", rate, "BANXICO_FIX", observed)
        if months:
            reserve_provider("BANXICO_FIX")
            for value, month in banxico.fetch_inpc_range(months[0], months[-1]):
                PriceIndex.objects.get_or_create(
                    month=month, defaults={"value": value, "provider": "BANXICO_SP1"}
                )
    except ProviderError as exc:
        return str(exc)
    return None


class AverageCostView(APIView):
    """Costo promedio actualizado (referencia). El POST trae de Banxico los datos que falten; solo se envían fechas."""

    def _result(self, request, year):
        out = average_cost_year(request.user, year, _tax_account(request))
        return {**out, "rows": _stringify(out["rows"]), "totals": _stringify([out["totals"]])[0]}

    def get(self, request, year):
        return Response(self._result(request, year))

    def post(self, request, year):
        out = average_cost_year(request.user, year, _tax_account(request))
        days, months = out["missing_fix"], out["missing_inpc"]
        reason = fetch_banxico(days, months)
        return Response({**self._result(request, year), "reason": reason})


class DividendTaxView(APIView):
    """10 % adicional de los dividendos extranjeros (referencia). El POST trae de Banxico el FIX que falte."""

    def get(self, request):
        return Response(dividend_tax(request.user))

    def post(self, request):
        reason = fetch_banxico(dividend_tax(request.user)["missing_fix"], [])
        return Response(dividend_tax(request.user) | {"reason": reason})


def _tax_account(request):
    account = request.query_params.get("account")
    if not account:
        return None
    if (
        not account.isdecimal()
        or not InvestmentAccount.objects.filter(owner=request.user, pk=int(account)).exists()
    ):
        raise NotFound("Cuenta no encontrada.")
    return int(account)


def _csv_text(value):
    """Neutraliza fórmulas en campos de texto, incluso tras espacios o caracteres de control."""
    text = str(value or "")
    return (
        "'" + text
        if text.lstrip(" \t\r\n").startswith(("=", "+", "-", "@")) or text.startswith(("\t", "\r", "\n"))
        else text
    )


class TaxYearExportView(APIView):
    def get(self, request, year):
        account_id = _tax_account(request)
        summary = year_summary(request.user, year, account_id)
        sales = sales_for_year(request.user, year, account_id)
        response = HttpResponse(content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = f'attachment; filename="ventas-{year}.csv"'
        response.write("\ufeff")
        writer = csv.writer(response)
        writer.writerow(
            [
                "Tipo",
                "Fecha México",
                "Cuenta",
                "Emisora",
                "Símbolo",
                "Moneda",
                "Cantidad",
                "Ingreso bruto",
                "Comisión",
                "Costo FIFO",
                "Resultado contable",
                "Pendientes",
                "Tipo de cambio venta (FIX)",
                "Ingreso neto MXN",
                "Costo MXN",
                "Resultado MXN (referencia)",
            ]
        )
        writer.writerow(["Aviso", year, "", "", "", "", "", "", "", "", "", _csv_text(summary["warning"])])
        for currency, totals in summary["by_currency"].items():
            writer.writerow(
                [
                    "Resumen",
                    year,
                    "",
                    "",
                    "",
                    _csv_text(currency),
                    "",
                    totals["gross_proceeds"],
                    totals["fees"],
                    totals["cost_basis_book"],
                    totals["realized_pnl_book"],
                    "",
                ]
            )
        from .fiscal import MX

        for sale in sales:
            writer.writerow(
                [
                    "Venta",
                    sale["executed_at"].astimezone(MX).isoformat(),
                    _csv_text(sale["account"]),
                    _csv_text(sale["instrument"]),
                    _csv_text(sale["ticker"]),
                    _csv_text(sale["currency"]),
                    sale["quantity"],
                    sale["gross_proceeds"],
                    sale["fees"],
                    sale["cost_basis_book"],
                    sale["realized_pnl_book"],
                    _csv_text("; ".join(sale["pending"])),
                    sale["fx_sale"],
                    sale["net_proceeds_mxn"],
                    sale["cost_mxn"],
                    sale["result_mxn"],
                ]
            )
        return response


class TaxYearXlsxView(APIView):
    def get(self, request, year):
        account_id = _tax_account(request)
        summary = year_summary(request.user, year, account_id)
        average = average_cost_year(request.user, year, account_id)
        content = build_xlsx(year, summary, sales_for_year(request.user, year, account_id), average)
        response = HttpResponse(
            content, content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
        response["Content-Disposition"] = f'attachment; filename="ventas-{year}.xlsx"'
        return response


class AccountantXlsxView(APIView):
    """Un solo libro con todos los ejercicios y todas las cuentas, para enviarlo al contador."""

    def get(self, request):
        content = build_accountant_xlsx(request.user, timezone.localdate())
        if content is None:
            raise NotFound("Todavía no hay ventas ni dividendos que resumir.")
        response = HttpResponse(
            content, content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
        response["Content-Disposition"] = 'attachment; filename="resumen-contador.xlsx"'
        return response


def _stringify(rows):
    return [{k: (str(v) if isinstance(v, Decimal) else v) for k, v in r.items()} for r in rows]
