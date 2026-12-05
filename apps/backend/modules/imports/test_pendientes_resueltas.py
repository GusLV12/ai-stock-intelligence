"""El estado de una baja entre reportes depende de si el libro tiene ventas que la expliquen (datos ficticios)."""

from datetime import timedelta
from decimal import Decimal as D

from modules.portfolio.services import record_buy, record_sell

from .pending import pending_sales
from .sync import apply_snapshot_sync
from .test_sync import D1, account, instrument, row, snap  # noqa: F401 - fixture

DAY = timedelta(days=1)


def holding(owner, qty="5"):
    ins = instrument("AAA")
    record_buy(account=owner, instrument=ins, quantity=D(qty), price=D(10), executed_at=D1 - 30 * DAY)
    return ins


def report(owner, qty, when):
    # El precio cambia con la fecha: dos reportes con las mismas cantidades no son el mismo archivo.
    other = row("ZZZ", 1, "$1.00", price=f"${when.day}.00")
    return snap(owner, [row("AAA", qty, "$10.00"), other], when)


def sell(owner, ins, qty, when, origin="IMPORT"):
    record_sell(account=owner, instrument=ins, quantity=D(qty), price=D(12), executed_at=when, origin=origin)


def states(owner):
    return [(p["status"], D(p["remaining"])) for p in pending_sales(owner)]


def test_aplicar_un_reporte_posterior_resuelve_la_baja_del_intermedio(account):  # noqa: F811
    holding(account)
    report(account, 5, D1)
    report(account, 2, D1 + 3 * DAY)  # aquí aparece la baja; este reporte nunca se aplica
    apply_snapshot_sync(report(account, 2, D1 + 12 * DAY))
    assert states(account) == [("estimada", 0)]


def test_una_venta_real_en_la_ventana_la_deja_registrada(account):  # noqa: F811
    ins = holding(account)
    report(account, 5, D1)
    report(account, 2, D1 + 3 * DAY)
    sell(account, ins, "3", D1 + 2 * DAY)
    assert states(account) == [("registrada", 0)]


def test_una_venta_que_cubre_una_parte_dice_cuanto_falta(account):  # noqa: F811
    ins = holding(account)
    report(account, 5, D1)
    report(account, 2, D1 + 3 * DAY)
    sell(account, ins, "1", D1 + 2 * DAY)
    assert states(account) == [("parcial", 2)]


def test_sin_ventas_sigue_pendiente(account):  # noqa: F811
    holding(account)
    report(account, 5, D1)
    report(account, 2, D1 + 3 * DAY)
    assert states(account) == [("pendiente_revision", 3)]


def test_si_se_recompro_antes_del_reporte_aplicado_falta_registrar_la_venta(account):  # noqa: F811
    holding(account)
    report(account, 5, D1)
    report(account, 2, D1 + 3 * DAY)
    apply_snapshot_sync(report(account, 5, D1 + 12 * DAY))  # el libro cuadra sin ninguna venta
    assert states(account) == [("falta_registrar", 3)]


def test_una_misma_venta_no_explica_dos_bajas(account):  # noqa: F811
    ins = holding(account)
    report(account, 5, D1)
    report(account, 3, D1 + 3 * DAY)
    report(account, 1, D1 + 6 * DAY)
    sell(
        account, ins, "3", D1 + 10 * DAY, origin="SNAPSHOT"
    )  # fechada al aplicar  # alcanza para la primera y 1 de la segunda
    assert states(account) == [("estimada", 0), ("parcial", 1)]


def test_una_venta_real_posterior_a_la_ventana_no_explica_la_baja(account):  # noqa: F811
    ins = holding(account)
    report(account, 5, D1)
    report(account, 2, D1 + 3 * DAY)
    sell(account, ins, "3", D1 + 20 * DAY)
    assert states(account) == [("pendiente_revision", 3)]
