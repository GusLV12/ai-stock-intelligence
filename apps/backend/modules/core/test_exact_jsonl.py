from datetime import UTC, datetime
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command

from modules.instruments.models import Instrument
from modules.pricing.models import MarketPrice
from modules.pricing.services import record_price

HORA = datetime(2026, 12, 30, 1, 33, 29, 403734, tzinfo=UTC)


@pytest.mark.django_db
@pytest.mark.parametrize(("formato", "microsegundos"), [("exacto", 403734), ("jsonl", 403000)])
def test_exportar_e_importar_conserva_los_microsegundos(tmp_path, formato, microsegundos):
    """`jsonl` queda como testigo: si Django deja de recortar, el formato propio ya no hace falta."""
    get_user_model().objects.create(username="ficticio", date_joined=HORA)
    ins = Instrument.objects.create(asset_class="STOCK", name="Ficticia", market="DEMO", quantity_scale=8)
    record_price(ins, Decimal("112.40000001"), "GBM_REPORT", HORA)
    precio = MarketPrice.objects.get().price
    archivo = tmp_path / f"datos.{formato}"
    call_command(
        "dumpdata", "auth.user", "instruments", "pricing", format=formato, output=str(archivo), verbosity=0
    )

    MarketPrice.objects.all().delete()
    Instrument.objects.all().delete()
    get_user_model().objects.all().delete()
    call_command("loaddata", str(archivo), verbosity=0)

    assert get_user_model().objects.get().date_joined == HORA.replace(microsecond=microsegundos)
    assert MarketPrice.objects.get().observed_at == HORA.replace(microsecond=microsegundos)
    assert MarketPrice.objects.get().price == precio
