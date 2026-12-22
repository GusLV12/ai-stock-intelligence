import io
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db.models import ProtectedError
from openpyxl import Workbook
from rest_framework.test import APIClient

from modules.accounts.models import InvestmentAccount
from modules.instruments.models import Instrument, InstrumentIdentifier
from modules.portfolio.services import record_buy
from modules.pricing.services import record_price

from .look_through import CompositionError, parse_file, parse_rows
from .models import FundComposition

URL = "/api/v1/portfolio/fund-compositions"
CSV = b"""Fondo ficticio,,
Datos al 30/11/2026,,
Ticker,Name,Weight (%)
AAA,Alfa Inc,10.5
BRK.B,Beta Inc,5
-,Futuros,1.5
CASH,Efectivo,2
CCC,Gama Inc,"60"
"""


def weights(rows):
    return {r["ticker"]: D(r["weight"]) for r in rows}


def test_lee_el_csv_de_la_emisora_con_avisos_arriba():
    rows, total = parse_file("fondo.csv", CSV)
    assert weights(rows) == {"CCC": D("0.6"), "AAA": D("0.105"), "BRK-B": D("0.05")}
    assert total == D("0.79")  # incluye lo que no se puede identificar


def test_excel_con_porcentajes_guardados_como_fraccion():
    book = Workbook()
    for row in (
        ["Holdings"],
        ["Holding name", "Ticker", "% of fund*"],
        ["Alfa", "AAA", 0.25],
        ["Beta", "BBB", 0.7],
    ):
        book.active.append(row)
    out = io.BytesIO()
    book.save(out)
    rows, total = parse_file("fondo.xlsx", out.getvalue())
    assert weights(rows) == {"BBB": D("0.7"), "AAA": D("0.25")} and total == D("0.95")


def test_suma_una_empresa_repetida_e_ignora_negativos_y_totales():
    rows, total = parse_rows(
        [["Symbol", "Weight"], ["AAA", "3%"], ["AAA", "2%"], ["BBB", "-1%"], ["TOTAL", "100%"]]
    )
    assert weights(rows) == {"AAA": D("0.05")} and total == D("0.05")


@pytest.mark.parametrize(
    ("name", "content", "message"),
    [
        ("x.pdf", b"%PDF", "CSV o XLSX"),
        ("x.csv", b"a,b\n1,2\n", "columnas de s"),
        ("x.csv", b"Ticker,Weight\nAAA,70\nBBB,60\n", "suman 130.0 %"),
        ("x.csv", b"Ticker,Weight\n-,70\n", "ninguna empresa"),
        ("x.xlsx", b"no es un excel", "No se pudo leer"),
    ],
)
def test_archivos_que_no_sirven_explican_el_motivo(name, content, message):
    with pytest.raises(CompositionError, match=message):
        parse_file(name, content)


@pytest.fixture
def world(db):
    user = get_user_model().objects.create_user("ana", password="x")
    acc = InvestmentAccount.objects.create(owner=user, name="GBM", broker="GBM_USA")
    for ticker, cls, qty in (("AAA", "STOCK", 6), ("ZZZ", "STOCK", 2), ("FND", "ETF", 2)):
        ins = Instrument.objects.create(asset_class=cls, name=ticker, quantity_scale=8)
        InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value=ticker)
        record_buy(
            account=acc,
            instrument=ins,
            quantity=D(qty),
            price=D(100),
            executed_at=datetime(2026, 1, 1, tzinfo=UTC),
        )
        record_price(ins, D(100), "MANUAL", datetime.now(UTC))
    client = APIClient()
    client.force_authenticate(user)
    return user, client


def upload(client, content=CSV, name="fondo.csv", ticker="FND", as_of=None):
    body = {
        "file": SimpleUploadedFile(name, content),
        "ticker": ticker,
        "as_of": as_of or date.today().isoformat(),
    }
    return client.post(URL, body, format="multipart")


def section(client):
    return client.get("/api/v1/portfolio/exposure").json()["etf_look_through"]


def test_suma_lo_directo_y_lo_que_hay_dentro_del_fondo(world):
    _, client = world
    assert section(client)["available"] is False
    assert upload(client).status_code == 201
    data = section(client)
    by = {c["ticker"]: c for c in data["companies"]}
    # Cartera de 1000: AAA 600, ZZZ 200 y FND 200, que tiene 10.5 % de AAA.
    assert (by["AAA"]["direct"], by["AAA"]["indirect"], by["AAA"]["total"]) == (
        "0.600000",
        "0.021000",
        "0.621000",
    )
    assert by["CCC"]["direct"] == "0.000000" and by["CCC"]["indirect"] == "0.120000"
    assert by["ZZZ"]["indirect"] == "0.000000" and by["AAA"]["funds"] == ["FND"]
    assert data["overlap"] == ["AAA"] and data["overlap_weight"] == "0.021000"
    assert data["unidentified"] == "0.049000"  # 24.5 % del fondo no trae símbolo o no está en el archivo
    assert sum(D(c["total"]) for c in data["companies"]) + D(data["unidentified"]) == 1
    assert data["funds"][0]["stale"] is False and data["note"] is None


def test_manda_la_fecha_de_los_datos_y_avisa_si_es_vieja(world):
    user, client = world
    old = (date.today() - timedelta(days=200)).isoformat()
    upload(client)
    upload(client, b"Ticker,Weight\nVIEJA,50\n", as_of=old)
    assert "VIEJA" not in {c["ticker"] for c in section(client)["companies"]}
    FundComposition.objects.filter(user=user, as_of=date.today()).update(
        as_of=date.fromisoformat(old) - timedelta(days=1)
    )
    data = section(client)
    assert "VIEJA" in {c["ticker"] for c in data["companies"]} and data["funds"][0]["stale"] is True


def test_no_duplica_ni_borra_y_valida_la_entrada(world):
    _, client = world
    assert upload(client).status_code == 201 and upload(client).status_code == 200
    assert FundComposition.objects.count() == 1
    with pytest.raises(ProtectedError):
        FundComposition.objects.get().delete()
    assert upload(client, ticker="AAA").status_code == 400  # no es un fondo
    assert upload(client, as_of="2999-01-01").status_code == 400
    assert upload(client, as_of="ayer").status_code == 400
    assert client.post(URL, {"ticker": "FND"}, format="multipart").status_code == 400
    other = APIClient()
    other.force_authenticate(get_user_model().objects.create_user("eva", password="x"))
    assert (
        other.get("/api/v1/portfolio/exposure").json().get("etf_look_through", {}).get("available")
        is not True
    )


def test_un_fondo_de_metales_no_pide_composicion(world):
    user, client = world
    ins = Instrument.objects.create(asset_class="ETF", name="Oro", quantity_scale=8)
    InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value="GLDM")
    account = InvestmentAccount.objects.get(owner=user)
    record_buy(
        account=account,
        instrument=ins,
        quantity=D(1),
        price=D(100),
        executed_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    record_price(ins, D(100), "MANUAL", datetime.now(UTC))
    data = client.get("/api/v1/portfolio/exposure").json()
    part = data["etf_look_through"]
    assert [f["ticker"] for f in part["funds"]] == ["FND"] and part["metal_funds"] == ["GLDM"]
    assert any(w.startswith("GLDM es un fondo de metales") for w in data["warnings"])
    assert "metales" in str(upload(client, ticker="GLDM").json())
    Instrument.objects.filter(identifiers__value="FND").update(asset_class="STOCK")
    part = section(client)
    assert part["funds"] == [] and part["note"] is None  # sin fondos de acciones no se muestra la sección
