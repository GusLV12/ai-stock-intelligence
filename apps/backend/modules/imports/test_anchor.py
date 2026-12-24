"""Libro desde estados de cuenta (datos ficticios; los PDF se simulan)."""

import sqlite3
from datetime import date
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from rest_framework.test import APIClient

from modules.accounts.models import InvestmentAccount
from modules.core.backup import BackupError
from modules.instruments.models import Instrument, InstrumentIdentifier
from modules.portfolio.models import CashEvent, Transaction
from modules.portfolio.services import get_position, record_buy

from . import anchor, backup, drivewealth_ledger
from .anchor import parse_statement, statement_history
from .backup import backup_database
from .services import ImportError_
from .test_drivewealth_ledger import OPENING_AT, cash, stmt

URL = "/api/v1/imports/statement-history"


@pytest.fixture
def account(db):
    user = get_user_model().objects.create_user("ancla", password="x")
    return InvestmentAccount.objects.create(owner=user, name="GBM", broker="GBM_USA")


def world(monkeypatch, months):
    """months: {nombre: (periodo, posiciones, filas)} sustituye a los PDF."""

    def reader(content):
        return {"document_type": "statement", "rows": months[content.decode()][2], "warnings": []}

    monkeypatch.setattr(drivewealth_ledger, "preview_drivewealth", reader)
    monkeypatch.setattr(anchor, "read_statement", lambda content: months[content.decode()][:2])
    return [(f"{name}.pdf", name.encode()) for name in months]


def held(**positions):
    return {t: (D(q), D(unit), D(q) * D(unit)) for t, (q, unit) in positions.items()}


def june_july():
    """1-jun: AAA 2 @10. Junio compra 1 AAA @13; julio vende 1 AAA y compra 4 BBB."""
    june = (date(2026, 6, 1), held(AAA=("3", "11")), [
        stmt("BUY", "AAA", "1", "13", "-13", date="2026-06-10"),
        cash("CDEP", "100", date="2026-06-02"),
    ])  # fmt: skip
    july = (date(2026, 7, 1), held(AAA=("2", "11"), BBB=("4", "5")), [
        stmt("SELL", "AAA", "1", "20", "20", date="2026-07-05"),
        stmt("BUY", "BBB", "4", "5", "-20", date="2026-07-06"),
        cash("DIV", "1.50", "AAA", date="2026-07-20"),
    ])  # fmt: skip
    return {"jun": june, "jul": july}


def old_opening(account):
    ins = Instrument.objects.create(asset_class="STOCK", name="AAA", quantity_scale=8)
    InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value="AAA")
    record_buy(
        account=account, instrument=ins, quantity=D(9), price=D(1), executed_at=OPENING_AT, origin="OPENING"
    )
    return ins


def position(account, ticker):
    return get_position(account, Instrument.objects.get(name=ticker))


def test_parser_de_un_estado():
    period, holdings = parse_statement([
        "   June 01, 2026 - June 30, 2026   ",
        "HOLDINGS",
        "  ACME CORP COM      AAA      1,234.50000000      10.00    12345.00   11.00",
        "  SWEEP              DWBDS    5.00000000          1.00     5.00",
    ])  # fmt: skip
    assert period == date(2026, 6, 1)
    assert holdings == {"AAA": (D("1234.50000000"), D("10.00"), D("12345.00"))}
    with pytest.raises(ImportError_, match="periodo o posiciones"):
        parse_statement(["sin nada"])


def test_la_vista_previa_no_escribe(account, monkeypatch):
    old_opening(account)
    result = statement_history(account, world(monkeypatch, june_july()), apply=False)
    assert result["applied"] is False and result["trades"] == 3 and result["cash_events"] == 2
    assert result["replaced_openings"] == 1
    assert Transaction.objects.count() == 1 and Transaction.objects.get().status == "CONFIRMED"
    assert not CashEvent.objects.exists()


def test_aplicar_reemplaza_la_apertura_y_deja_el_libro_como_el_ultimo_estado(account, monkeypatch):
    ins = old_opening(account)
    result = statement_history(account, world(monkeypatch, june_july()), apply=True)
    assert result["positions"] == 2 and result["from"] == "2026-06-01" and result["to"] == "2026-07-31"
    assert (position(account, "AAA").quantity, position(account, "BBB").quantity) == (2, 4)
    assert Transaction.objects.filter(instrument=ins, status="REVERSED").count() == 1  # no se borra
    opening = Transaction.objects.get(origin="OPENING", status="CONFIRMED")
    # costo al 1-jun = costo total de junio (33) menos la compra de junio (13)
    assert (opening.quantity, opening.price_per_unit) == (D(2), D(10))
    assert position(account, "AAA").realized_pnl == D(10)  # vende 1 del lote de 10 a 20
    assert CashEvent.objects.count() == 2


def test_volver_a_cargar_no_duplica(account, monkeypatch):
    files = world(monkeypatch, june_july())
    statement_history(account, files, apply=True)
    before = Transaction.objects.filter(status="CONFIRMED").count()
    with pytest.raises(ImportError_, match="además de los saldos de apertura"):
        statement_history(account, files, apply=True)
    assert Transaction.objects.filter(status="CONFIRMED").count() == before


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda m: m.update(sep=(date(2026, 9, 1), {}, [])), "Falta el estado de 08/2026"),
        (lambda m: m.update(jul=(date(2026, 7, 1), held(AAA=("7", "11")), m["jul"][2])), "no cuadra"),
    ],
)
def test_meses_que_faltan_o_no_cuadran_no_guardan_nada(account, monkeypatch, change, message):
    old_opening(account)
    months = june_july()
    change(months)
    with pytest.raises(ImportError_, match=message):
        statement_history(account, world(monkeypatch, months), apply=True)
    assert Transaction.objects.get().status == "CONFIRMED" and not CashEvent.objects.exists()


def test_un_solo_estado(account, monkeypatch):
    months = june_july()
    del months["jul"]
    result = statement_history(account, world(monkeypatch, months), apply=True)
    assert result["trades"] == 1 and position(account, "AAA").quantity == 3


def test_con_operaciones_manuales_no_se_reconstruye(account, monkeypatch):
    ins = old_opening(account)
    record_buy(account=account, instrument=ins, quantity=D(1), price=D(1), executed_at=OPENING_AT)
    with pytest.raises(ImportError_, match="además de los saldos"):
        statement_history(account, world(monkeypatch, june_july()), apply=True)


def test_api_permisos_vista_previa_y_aplicacion(account, monkeypatch):
    world(monkeypatch, june_july())

    def upload(client, **extra):
        files = [SimpleUploadedFile(f"{n}.pdf", n.encode()) for n in ("jun", "jul")]
        return client.post(URL, {"account": account.id, "files": files, **extra}, format="multipart")

    assert upload(APIClient()).status_code in (401, 403)
    other = APIClient()
    other.force_authenticate(get_user_model().objects.create_user("otro", password="x"))
    assert upload(other).status_code == 400
    client = APIClient()
    client.force_authenticate(account.owner)
    preview = upload(client)
    assert preview.status_code == 200 and preview.json()["applied"] is False
    assert not Transaction.objects.exists()
    done = upload(client, confirm="true")
    assert done.status_code == 200 and done.json()["applied"] is True
    assert Transaction.objects.filter(status="CONFIRMED").exists()


def test_la_comparacion_no_repite_emisoras_con_varios_lotes(account):
    from .snapshots import import_snapshot, reconcile
    from .test_snapshots import AS_OF, ROWS, make_xlsx

    ins = Instrument.objects.create(asset_class="STOCK", name="ZZZ", quantity_scale=8)
    InstrumentIdentifier.objects.create(instrument=ins, kind="TICKER", value="ZZZ")
    for day in (1, 2, 3):
        record_buy(
            account=account, instrument=ins, quantity=D(1), price=D(10), executed_at=AS_OF.replace(day=day)
        )
    snap = import_snapshot(account, make_xlsx(ROWS), as_of=AS_OF)
    tickers = [r["ticker"] for r in reconcile(snap)]
    assert len(tickers) == len(set(tickers)) and tickers.count("ZZZ") == 1


def test_si_el_respaldo_falla_no_se_escribe_y_se_explica(account, monkeypatch):
    world(monkeypatch, june_july())

    def broken(label):
        raise sqlite3.OperationalError("disco lleno")

    monkeypatch.setattr(anchor, "backup_database", broken)
    client = APIClient(raise_request_exception=False)
    client.force_authenticate(account.owner)
    files = [SimpleUploadedFile(f"{n}.pdf", n.encode()) for n in ("jun", "jul")]
    response = client.post(
        URL, {"account": account.id, "files": files, "confirm": "true"}, format="multipart"
    )
    assert response.status_code == 400 and "respaldar" in response.json()["detail"]
    assert not Transaction.objects.exists()


@pytest.mark.skipif(connection.vendor != "sqlite", reason="prueba la copia de un archivo SQLite")
def test_el_respaldo_no_se_omite_por_el_nombre_de_la_carpeta(tmp_path, monkeypatch, db):
    folder = tmp_path / "memory"
    folder.mkdir()
    base = folder / "base.sqlite3"
    sqlite3.connect(base).close()
    base.write_bytes(b"")
    monkeypatch.setitem(connection.settings_dict, "NAME", str(base))
    assert backup_database("prueba") is not None


@pytest.mark.skipif(connection.vendor != "sqlite", reason="simula PostgreSQL desde SQLite")
def test_con_postgres_la_copia_previa_es_el_respaldo_cifrado(tmp_path, monkeypatch, db):
    made = tmp_path / "asi-backup-x.asibak"

    def create(folder):
        made.write_bytes(b"x")
        return made

    monkeypatch.setattr(connection, "vendor", "postgresql")
    monkeypatch.setattr(backup, "create_backup", create)
    monkeypatch.setattr(backup, "verify_backup", lambda path: {"ok": True})
    monkeypatch.setenv("BACKUP_DIR", str(tmp_path))
    assert backup_database("prueba") == made.name

    # Un respaldo que no se puede comprobar no cuenta, y no se deja a medias.
    monkeypatch.setattr(backup, "verify_backup", lambda path: {"ok": False})
    with pytest.raises(OSError, match="verificación"):
        backup_database("prueba")
    assert not made.exists()

    def without_key(folder):
        raise BackupError("Falta BACKUP_KEY")

    monkeypatch.setattr(backup, "create_backup", without_key)
    with pytest.raises(OSError, match="BACKUP_KEY"):
        backup_database("prueba")
    monkeypatch.delenv("BACKUP_DIR")
    with pytest.raises(OSError, match="BACKUP_DIR"):
        backup_database("prueba")
