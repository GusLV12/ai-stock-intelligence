"""Comparables de la ficha: datos ficticios, sin red."""

from datetime import UTC, datetime
from decimal import Decimal as D

import pytest

from modules.instruments.known import FUNDS, PEER_GROUPS, peers_of
from modules.instruments.models import Instrument, InstrumentIdentifier
from modules.pricing.services import record_price

from .multiples import comparables
from .services import import_financials


def emisora(ticker, price=None, income=None, **extra):
    ins = Instrument.objects.create(**{"asset_class": "STOCK", "name": ticker, "currency": "USD", **extra})
    InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value=ticker)
    if price is not None:
        record_price(
            instrument=ins, price=D(price), currency="USD", provider="T",
            observed_at=datetime(2026, 6, 1, tzinfo=UTC),
        )  # fmt: skip
    if income is not None:
        import_financials(
            [{"ticker": ticker, "currency": "USD", "fiscal_year": 2025, "period_end": "2025-12-31",
              "net_income": income, "revenue": "100", "shares_outstanding": "10"}],
            "CSV",
        )  # fmt: skip
    return ins


def test_ninguna_emisora_esta_en_dos_giros_ni_es_un_fondo():
    todas = [t for members in PEER_GROUPS.values() for t in members]
    assert len(todas) == len(set(todas))
    assert not set(todas) & FUNDS


def test_peers_of_no_incluye_a_la_propia():
    group, peers = peers_of(" nvda ")
    assert group == "Semiconductores" and "AMD" in peers and "NVDA" not in peers
    assert peers_of("GLDM") == (None, ())


@pytest.mark.django_db
def test_mediana_excluye_a_la_propia_y_exige_tres_datos():
    nvda = emisora("NVDA", "1000", "10")  # P/E 1000: movería la mediana si contara
    emisora("AMD", "20", "10")  # P/E 20
    emisora("MU", "10", "10")  # P/E 10
    result = comparables(nvda, "NVDA")
    assert [r["ticker"] for r in result["rows"]] == ["AMD", "MU"]
    assert result["median"]["pe"] is None  # dos datos no bastan
    emisora("AVGO", "60", "10")  # P/E 60
    result = comparables(nvda, "NVDA")
    assert result["median"]["pe"] == "20.00" and result["median_recent"]["pe"] == "20.00"
    assert result["median"]["ev_ebitda"] is None  # nadie tiene el dato
    assert result["median_recent"] == result["median"]  # sin 12 meses, todas las columnas salen del ejercicio


@pytest.mark.django_db
def test_no_muestra_las_de_investigacion_y_explica_las_que_no_tienen_datos():
    nvda = emisora("NVDA", "10", "10")
    emisora("INTC", "10", "10", research_only=True)
    emisora("AMD", "10")
    rows = comparables(nvda, "NVDA")["rows"]
    assert [(r["ticker"], r["reason"]) for r in rows] == [("AMD", "Sin estados financieros cargados.")]


@pytest.mark.django_db
def test_sin_giro_no_compara_con_nadie():
    otra = emisora("ZZZZ", "10", "10")
    emisora("AMD", "10", "10")
    result = comparables(otra, "ZZZZ")
    assert result["group"] is None and result["rows"] == []
