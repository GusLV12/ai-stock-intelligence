from importlib import import_module

import pytest
from django.apps import apps

from modules.imports.snapshots import create_instrument_for
from modules.quant.universe import ensure_universe

from .known import asset_class_for
from .models import Instrument, InstrumentIdentifier


@pytest.mark.django_db
def test_una_emisora_nueva_del_reporte_recibe_su_clase():
    assert create_instrument_for("SAP").asset_class == "ADR"
    assert create_instrument_for("VOO").asset_class == "ETF"
    assert create_instrument_for("AAA").asset_class == "STOCK"
    assert {t: i.asset_class for t, i in ensure_universe(["TSM", "KO"]).items()} == {
        "TSM": "ADR",
        "KO": "STOCK",
    }
    assert asset_class_for(" tsm ") == "ADR" and asset_class_for("ASML") == asset_class_for("NU") == "STOCK"


@pytest.mark.django_db
def test_la_migracion_solo_corrige_las_emisoras_en_dolares_marcadas_como_accion():
    def add(ticker, currency="USD", asset_class="STOCK"):
        ins = Instrument.objects.create(asset_class=asset_class, name=ticker, currency=currency)
        InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value=ticker)
        return ins

    rows = [add("SONY"), add("GLDM"), add("AAA"), add("SAP", "EUR"), add("PSLV", asset_class="CRYPTO")]
    import_module("modules.instruments.migrations.0004_clase_adr_y_fondos").classify(apps, None)
    for row in rows:
        row.refresh_from_db()
    assert [r.asset_class for r in rows] == ["ADR", "ETF", "STOCK", "STOCK", "CRYPTO"]


@pytest.mark.django_db
def test_vwo_es_un_fondo_y_la_migracion_lo_corrige():
    assert asset_class_for("VWO") == "ETF"
    ins = Instrument.objects.create(asset_class="STOCK", name="VWO", currency="USD")
    InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value="VWO")
    import_module("modules.instruments.migrations.0005_vwo_es_un_fondo").classify(apps, None)
    ins.refresh_from_db()
    assert ins.asset_class == "ETF"


@pytest.mark.django_db
def test_los_bancos_se_marcan_al_crear_la_emisora_y_en_la_migracion():
    assert create_instrument_for("NU").sector_kind == "bank"
    assert create_instrument_for("MA").sector_kind == "non_financial"
    assert ensure_universe(["JPM"])["JPM"].sector_kind == "bank"
    rows = []
    for ticker, currency in (("BAC", "USD"), ("KO", "USD"), ("GS", "MXN")):
        ins = Instrument.objects.create(asset_class="STOCK", name=ticker, currency=currency)
        InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value=ticker)
        rows.append(ins)
    import_module("modules.instruments.migrations.0006_bancos").mark_banks(apps, None)
    for row in rows:
        row.refresh_from_db()
    assert [r.sector_kind for r in rows] == ["bank", "non_financial", "non_financial"]
