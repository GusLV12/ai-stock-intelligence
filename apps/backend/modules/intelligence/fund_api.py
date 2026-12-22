import hashlib
from datetime import date

from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from modules.instruments.known import METAL_FUNDS
from modules.instruments.models import Instrument

from .look_through import CompositionError, parse_file
from .models import FundComposition

MAX_UPLOAD_BYTES = 5 * 1024 * 1024


def latest_compositions(user) -> dict:
    """{instrument_id: la composición de fecha más reciente (y, a igual fecha, la última cargada)}."""
    out = {}
    for c in FundComposition.objects.filter(user=user):  # ya vienen de la más reciente a la más antigua
        out.setdefault(c.instrument_id, c)
    return out


class FundCompositionView(APIView):
    """Multipart: `file` (CSV o XLSX de la emisora del fondo), `ticker` y `as_of` (fecha de los datos)."""

    parser_classes = [MultiPartParser]

    def post(self, request):
        upload = request.FILES.get("file")
        if upload is None:
            raise serializers.ValidationError({"file": "Elige el archivo de composición."})
        if upload.size > MAX_UPLOAD_BYTES:
            raise serializers.ValidationError({"file": "El archivo supera 5 MB."})
        try:
            as_of = date.fromisoformat(str(request.data.get("as_of", "")))
        except ValueError:
            raise serializers.ValidationError(
                {"as_of": "Indica la fecha de los datos (AAAA-MM-DD)."}
            ) from None
        if not date(2000, 1, 1) <= as_of <= timezone.localdate():
            raise serializers.ValidationError({"as_of": "La fecha de los datos no puede ser futura."})
        ticker = str(request.data.get("ticker", "")).strip()
        funds = list(
            Instrument.objects.filter(
                asset_class="ETF", identifiers__kind="TICKER", identifiers__value__iexact=ticker
            ).distinct()[:2]
        )
        if len(funds) != 1:
            raise serializers.ValidationError({"ticker": "Elige uno de tus fondos."})
        if ticker.upper() in METAL_FUNDS:
            raise serializers.ValidationError(
                {"ticker": f"{ticker.upper()} es un fondo de metales: no contiene empresas."}
            )
        content = upload.read()
        try:
            rows, total = parse_file(upload.name or "", content)
        except CompositionError as exc:
            raise serializers.ValidationError({"file": str(exc)}) from exc
        sha = hashlib.sha256(content).hexdigest()
        same = FundComposition.objects.filter(
            user=request.user, instrument=funds[0], as_of=as_of, file_sha256=sha
        ).first()
        saved = same or FundComposition.objects.create(
            user=request.user, instrument=funds[0], as_of=as_of, filename=(upload.name or "")[:255],
            file_sha256=sha, rows=rows, total_weight=total,
        )  # fmt: skip
        return Response(
            {
                "id": saved.id,
                "created": same is None,
                "companies": len(saved.rows),
                "total_weight": str(total),
            },
            status=status.HTTP_200_OK if same else status.HTTP_201_CREATED,
        )
