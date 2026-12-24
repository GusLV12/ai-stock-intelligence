from datetime import date

import pytest
from django.contrib.auth import get_user_model

from .agent import omitted_issuers, run_chat, unknown_dates, unverified_numbers, wrong_currency
from .brief import brief, only_asked, transaction_args
from .ollama import OllamaClient
from .test_agent import FakeClient, call, say
from .toolkit import MAX_RESULT_CHARS, to_model_text

HOY = date(2026, 12, 24)


def posicion(ticker, valor):
    campos = {
        "quantity": "1.23456789",
        "cost_basis": "100.00",
        "market_price": "10.00",
        "unrealized_pnl": "-5.00",
    }
    return {"ticker": ticker, "currency": "USD", "market_value": valor, "weight_pct": "4.00", "unrealized_pct": "-5.00", **campos}  # fmt: skip


def test_veinticinco_posiciones_caben_enteras_y_ordenadas():
    data = {"positions": [posicion(f"EMI{i}", f"{i * 100}.00") for i in range(1, 26)]}
    text = to_model_text({"ok": True, "data": data}, "list_positions")
    assert len(text) <= MAX_RESULT_CHARS and "incompleta" not in text
    assert "Posiciones abiertas: 25" in text and "La mayor es EMI25: 2500.00 USD" in text
    assert text.index("EMI24") < text.index("EMI1:")


def test_si_no_cabe_lo_dice_y_los_conteos_son_del_total():
    row = {"date": "2026-11-25T17:00:00+00:00", "instrument": "AAA", "operation": "BUY", "quantity": "1", "price": "10", "fees": "0.2600014685", "currency": "USD"}  # fmt: skip
    data = {"period": {"start": "2026-09-25", "end": "2026-12-24"}, "transactions": [{**row, "instrument": f"E{i}"} for i in range(150)] + [{**row, "operation": "SELL"}]}  # fmt: skip
    text = brief("get_transactions", data, 1000)
    assert len(text) <= 1000 and "151 operaciones: 150 compras y 1 ventas" in text and "incompleta" in text
    full = brief("get_transactions", data, 4500)
    assert "Ventas por emisora: AAA 1." in full and full.count("\n- ") == 15 and "incompleta" not in full
    assert "comisión 0.26 USD" in full
    assert "no hay operaciones" in brief("get_transactions", {**data, "transactions": []}, 1500)


def test_los_importes_del_resumen_llevan_su_moneda():
    data = {
        "position_count": 2,
        "totals_by_currency": {
            "USD": {"total_value": "300.00", "unrealized_pnl": "-20.00", "realized_pnl": None}
        },
        "fx": {"total_value_mxn": "6000.00", "rate": "20", "provider": "X", "observed_at": "2026-12-18"},
    }
    text = brief("portfolio_summary", data, 4000)
    assert "300.00 USD" in text and "-20.00 USD" in text and "6000.00 MXN" in text
    assert "ganancia o pérdida realizada: no disponible" in text
    assert wrong_currency("Vale 300.00 USD (6,000.00 MXN) y pierde **-20.00 MXN**.", [text]) == ["-20.00 MXN"]
    assert wrong_currency("Vale MXN 300.00", [text]) == ["300.00 MXN"]


@pytest.mark.parametrize(
    ("pregunta", "inicio", "fin"),
    [
        ("¿Qué operaciones hice en los últimos 90 días?", "2026-09-25", None),
        ("¿Qué compré en los últimos 3 meses?", "2026-09-24", None),
        ("¿Qué compré la última semana?", "2026-12-17", None),
        ("¿Qué vendí en 2025?", "2025-01-01", "2025-12-31"),
        ("¿Qué vendí este año?", "2026-01-01", None),
        ("¿Qué operaciones tengo?", None, None),
    ],
)
def test_el_periodo_sale_de_la_pregunta_y_no_del_modelo(pregunta, inicio, fin):
    args = transaction_args(pregunta, {"start": "2023-01-01", "end": "2023-02-01", "limit": 1}, HOY)
    assert (args.get("start"), args.get("end"), args["limit"]) == (inicio, fin, 200)


def test_meses_cortos_y_fechas_explicitas():
    assert transaction_args("el último mes", {}, date(2026, 3, 31))["start"] == "2026-02-28"
    assert transaction_args("los últimos 12 meses", {}, date(2026, 12, 31))["start"] == "2025-12-31"
    modelo = {"start": "2026-10-01", "end": "2026-10-15"}
    assert transaction_args("¿Qué compré del 1/10 al 15/10?", modelo, HOY) == {"limit": 200, **modelo}
    assert transaction_args("¿Qué compré entre octubre y noviembre?", modelo, HOY) == {"limit": 200, **modelo}


@pytest.mark.parametrize(
    ("pregunta", "hoy", "inicio", "fin"),
    [
        ("¿Qué compré en noviembre?", HOY, "2026-11-01", "2026-11-30"),
        ("¿Qué compré en diciembre?", date(2027, 1, 5), "2026-12-01", "2026-12-31"),
        ("¿Qué compré en febrero de 2024?", HOY, "2024-02-01", "2024-02-29"),
    ],
)
def test_un_mes_nombrado_da_ese_mes(pregunta, hoy, inicio, fin):
    args = transaction_args(pregunta, {"start": "2023-01-01"}, hoy)
    assert (args["start"], args["end"]) == (inicio, fin)


def test_una_orden_en_partes_va_en_un_renglon():
    row = {"date": "2025-07-15T13:30:32+00:00", "instrument": "AAA", "operation": "SELL", "quantity": "6", "price": "53.86", "fees": "0.10", "currency": "USD"}  # fmt: skip
    data = {"period": {}, "transactions": [row, {**row, "quantity": "0.55341237", "fees": "0.05"}]}
    text = brief("get_transactions", data, 2000)
    assert (
        "6.55341237 títulos a 53.86 USD, comisión 0.15 USD (en 2 partes)" in text and "2 operaciones" in text
    )


def test_un_historial_largo_no_desplaza_las_reglas(db):
    user = get_user_model().objects.create_user("ana", password="x")
    history = [{"role": "user", "content": "a" * 1400}, {"role": "assistant", "content": "b" * 1000}]
    model = FakeClient(say("Hola."))
    run_chat(user, "Hola", history, model)
    assert [m["content"][0] for m in model.seen[0][1:-1]] == ["b"]


def test_varias_herramientas_comparten_el_espacio(db):
    user = get_user_model().objects.create_user("ana", password="x")
    data = {"positions": [posicion(f"EMI{i}", "100.00") for i in range(60)]}
    model = FakeClient(call("list_positions"), call("list_positions"), say("Listo."))
    run_chat(user, "¿Qué posiciones tengo?", [], model, execute=lambda *_: {"ok": True, "data": data})
    sent = [m["content"] for m in model.seen[-1] if m["role"] == "tool"]
    assert len(sent) == 2 and sum(map(len, sent)) <= MAX_RESULT_CHARS + 400


def test_si_solo_pregunta_por_ventas_solo_van_las_ventas(db):
    user = get_user_model().objects.create_user("ana", password="x")
    row = {"date": "2025-07-15T13:30:32+00:00", "instrument": "AAA", "operation": "SELL", "quantity": "6", "price": "53.86", "fees": "0", "currency": "USD"}  # fmt: skip
    data = {"period": {"start": "2025-01-01", "end": "2025-12-31"}, "transactions": [{**row, "operation": "BUY", "instrument": "BBB"}] * 30 + [row]}  # fmt: skip
    model = FakeClient(call("get_transactions"), say("Vendiste AAA el 2025-12-30, no el 2025-07-15."))
    res = run_chat(user, "¿Qué vendí en 2025?", [], model, execute=lambda *_: {"ok": True, "data": data})
    sent = model.seen[-1][-1]["content"]
    assert "0 compras y 1 ventas" in sent and "2025-07-15 venta AAA" in sent and "BBB" not in sent
    assert res.unverified_numbers == ["2025-12-30"]
    assert res.facts == [
        {"tool": "get_transactions", "text": sent}
    ]  # la pantalla muestra lo mismo que recibió el modelo
    model = FakeClient(call("get_transactions"), say("El 15 de julio de 2025 y el 30 de diciembre de 2025."))
    res = run_chat(user, "¿Qué vendí en 2025?", [], model, execute=lambda *_: {"ok": True, "data": data})
    assert res.unverified_numbers == ["2025-12-30"]
    assert (
        only_asked("¿Qué compras y ventas hice?", data) is data
        and only_asked("¿Qué operaciones hice?", data) is data
    )
    assert len(only_asked("¿Qué compré?", data)["transactions"]) == 30


def test_una_respuesta_cortada_lo_dice(db):
    user = get_user_model().objects.create_user("ana", password="x")
    assert (
        "cortada" in run_chat(user, "Hola", [], FakeClient({**say("Puedo ayudarte con"), "cut": True})).answer
    )
    http = lambda *_: {"message": {"content": "Puedo"}, "done_reason": "length"}
    assert OllamaClient(http=http).chat([], [])["cut"] is True


@pytest.mark.parametrize(
    ("pregunta", "respuesta", "faltan"),
    [
        ("¿Qué compré en noviembre?", "Lo más reciente fue AMD.", ["MU", "V"]),
        ("¿Qué compré en noviembre?", "AMD, MU y V.", []),
        ("¿Qué operaciones hice?", "Vi AMD y MUCHAS más.", ["MU", "V"]),  # MUCHAS no es MU
        ("¿Qué compré de MU?", "Una compra.", ["MU"]),
        ("¿Cuántas compras hice?", "3 compras.", []),
        ("¿Cuál fue mi última compra?", "AMD.", []),
        ("¿Qué compré más caro?", "AMD.", []),
    ],
)
def test_avisa_de_las_emisoras_que_faltan(pregunta, respuesta, faltan):
    data = {"transactions": [{"instrument": i} for i in ("AMD", "MU", "AMD", "V")]}
    assert omitted_issuers(pregunta, respuesta, [("get_transactions", {"ok": True, "data": data})]) == faltan


def test_las_posiciones_que_faltan_tambien_se_avisan(db):
    user = get_user_model().objects.create_user("ana", password="x")
    data = {"positions": [posicion("AAA", "2.00"), posicion("BBB", "1.00")]}

    def ask(question):
        model = FakeClient(call("list_positions"), say("Tienes AAA."))
        return run_chat(user, question, [], model, execute=lambda *_: {"ok": True, "data": data}).omitted

    assert ask("Lista mis posiciones") == ["BBB"] and ask("¿Cuál es mi posición más grande?") == []


def test_las_fechas_sin_ano_se_comprueban_y_no_son_cifras():
    data = ["- 2026-11-25 compra AMD: 1 títulos a 377.32 USD"]
    answer = "AMD el 25 de noviembre y otra el 26 de noviembre."
    assert unverified_numbers(answer, []) == [] and unknown_dates(answer, data) == ["26 de noviembre"]
