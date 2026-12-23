from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from modules.instruments.models import Instrument

from .api import _bars_for, _freshness
from .models import TechnicalClose
from .split_view import split_factors


def test_split_2_a_1_lleva_lo_anterior_a_la_base_actual():
    assert split_factors([(98, 49), (100, 50), (51, 51), (52, 52)]) == [0.5, 0.5, 1.0, 1.0]


def test_split_inverso_y_dos_splits_seguidos():
    assert split_factors([(1, 10), (1.02, 10.2), (10.1, 10.1)]) == pytest.approx([10, 10, 1])
    assert split_factors([(120, 20), (60, 20), (20, 20)]) == pytest.approx([1 / 6, 1 / 3, 1])


def test_ajuste_por_dividendos_acumulado_no_estorba():
    rows = [(100, 47.5), (101, 48), (51, 48.5), (52, 49.4)]  # pagos anteriores y posteriores
    assert split_factors(rows) == [0.5, 0.5, 1.0, 1.0]


@pytest.mark.parametrize(
    "rows",
    [
        [(100, 100), (50, 50)],  # caída real del 50 %: el ajustado cae igual
        [(100, 80), (80, 80)],  # dividendo extraordinario del 20 %
        [(100, 100), (100, 50), (101, 50.5)],  # ajuste viejo sin actualizar: el cierre no se movió
        [(100, None), (50, 50)],  # sin ajustado no hay evidencia
        [],
    ],
)
def test_no_se_ajusta_sin_las_dos_evidencias(rows):
    assert split_factors(rows) == [1.0] * len(rows)


@pytest.mark.django_db
def test_las_velas_se_ajustan_al_leer_y_lo_guardado_no_cambia():
    ins = Instrument.objects.create(asset_class="STOCK", name="Divide")
    start = date(2026, 1, 1)
    for i in range(60):
        close = Decimal(100 if i < 40 else 50)
        TechnicalClose.objects.create(
            instrument=ins, date=start + timedelta(i), close=close, open=close, high=close + 2, low=close - 2,
            volume=1000, adj_close=50, currency="USD", provider="P",
        )  # fmt: skip
    bars, provider = _bars_for(ins.id, 60)
    assert {b["close"] for b in bars} == {50.0}
    assert (bars[0]["high"], bars[0]["volume"]) == (51.0, 2000)
    assert (bars[-1]["high"], bars[-1]["volume"]) == (52.0, 1000)
    assert _freshness(bars, provider)["split_adjusted_until"] == start + timedelta(39)
    assert TechnicalClose.objects.filter(close=100).count() == 40


def test_la_antiguedad_cuenta_dias_de_mexico_y_no_de_utc(monkeypatch):
    monkeypatch.setattr(
        "django.utils.timezone.now", lambda: datetime(2026, 12, 23, 1, 0, tzinfo=UTC)
    )  # 22/12, 7 p.m.
    assert _freshness([{"date": date(2026, 12, 22)}], "YAHOO_UNOFFICIAL")["age_days"] == 0
