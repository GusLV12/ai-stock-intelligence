"""Múltiplos de las emisoras en cartera y descarga de sus informes anuales de la SEC."""

from rest_framework.response import Response
from rest_framework.views import APIView

from modules.instruments.models import Instrument
from modules.technical.api import _held_instrument_ids

from .multiples import for_instrument
from .sec import SecClient, SecError, SecNotSupported, annual_rows
from .services import FundamentalsError, import_financials

BATCH = 4  # por petición: el intermediario web corta las respuestas largas


def _held(user) -> list[tuple[str, Instrument]]:
    rows = Instrument.objects.filter(id__in=_held_instrument_ids(user)).prefetch_related("identifiers")
    return sorted(
        ((next((i.value for i in r.identifiers.all() if i.kind == "TICKER"), r.name), r) for r in rows),
        key=lambda pair: (pair[0], pair[1].id),
    )


class MultiplesView(APIView):
    def get(self, request):
        return Response([for_instrument(instrument, ticker) for ticker, instrument in _held(request.user)])


class MultiplesRefreshView(APIView):
    """Solo envía a la SEC los símbolos y el contacto que el usuario definió en SEC_CONTACT."""

    def post(self, request):
        data = request.data if isinstance(request.data, dict) else {}
        offset = data.get("offset", 0)
        offset = offset if isinstance(offset, int) and offset >= 0 else 0
        stocks = [t for t, i in _held(request.user) if i.asset_class in ("STOCK", "ADR")]
        try:
            client = SecClient()
        except SecError as exc:
            return Response({"reason": str(exc), "next_offset": None, "total": len(stocks), "skipped": {}})
        skipped = {}
        for ticker in stocks[offset : offset + BATCH]:
            try:
                import_financials(annual_rows(ticker, client.company_facts(ticker), years=5), "SEC_EDGAR")
            except (SecNotSupported, SecError, FundamentalsError) as exc:
                skipped[ticker] = str(exc)
        done = offset + BATCH
        return Response(
            {"reason": None, "next_offset": done if done < len(stocks) else None, "total": len(stocks),
             "skipped": skipped}
        )  # fmt: skip
