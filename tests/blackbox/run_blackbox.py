# ruff: noqa: RUF059, BLE001, PLC3002
"""Pruebas de caja negra del portafolio (ver docs/qa/portafolio-caja-negra.md).

Solo habla HTTP con la API, como la pantalla. Los resultados esperados se calculan aquí con aritmética propia.
Usa la biblioteca estándar y openpyxl (el intérprete del backend lo trae).

  --spawn   crea una base temporal, levanta su propio backend (puerto 8020) y lo apaga al terminar
  --base    usa una instancia existente (la contraseña va en la variable BB_PASS, nunca en un archivo)
"""

import argparse
import io
import json
import os
import secrets
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid
from datetime import UTC, datetime
from decimal import Decimal as D
from http.cookiejar import CookieJar
from pathlib import Path

import openpyxl

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "apps" / "backend"
RESULTS = []


# --- cliente HTTP ------------------------------------------------------------------------------


class Client:
    def __init__(self, base):
        self.base = base.rstrip("/")
        self.jar = CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def raw(self, method, path, data=None, headers=None):
        req = urllib.request.Request(self.base + path, data=data, method=method, headers=headers or {})
        try:
            with self.opener.open(req, timeout=120) as res:
                return res.status, res.read()
        except urllib.error.HTTPError as err:
            return err.code, err.read()

    def csrf(self):
        _, body = self.raw("GET", "/api/v1/auth/csrf")
        return json.loads(body)["csrf_token"]

    def call(self, method, path, body=None):
        headers = {}
        data = None
        if method != "GET":
            headers["X-CSRFToken"] = self.csrf()
            headers["Content-Type"] = "application/json"
            data = json.dumps(body or {}).encode()
        status, raw = self.raw(method, path, data, headers)
        try:
            return status, json.loads(raw) if raw else None
        except ValueError:
            return status, raw

    def get(self, path):
        return self.call("GET", path)

    def post(self, path, body=None):
        return self.call("POST", path, body)

    def upload(self, path, files, fields=None, field="file"):
        boundary = uuid.uuid4().hex
        parts = []
        for key, value in (fields or {}).items():
            parts.append(
                f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode()
            )
        for name, content in files:
            parts.append(
                f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"; filename="{name}"\r\n'
                "Content-Type: application/octet-stream\r\n\r\n".encode()
                + content
                + b"\r\n"
            )
        parts.append(f"--{boundary}--\r\n".encode())
        headers = {"X-CSRFToken": self.csrf(), "Content-Type": f"multipart/form-data; boundary={boundary}"}
        status, raw = self.raw("POST", path, b"".join(parts), headers)
        try:
            return status, json.loads(raw) if raw else None
        except ValueError:
            return status, raw

    def login(self, user, password):
        status, body = self.post("/api/v1/auth/login", {"username": user, "password": password})
        if status != 200:
            raise SystemExit(f"No se pudo iniciar sesión ({status}).")


# --- registro de resultados --------------------------------------------------------------------


def check(case, rule, what, expected, got, ok=None):
    ok = (expected == got) if ok is None else ok
    RESULTS.append(
        {"case": case, "rule": rule, "what": what, "expected": str(expected), "got": str(got), "ok": bool(ok)}
    )
    print(
        f"[{'OK ' if ok else 'FALLA'}] {case} {what}"
        + ("" if ok else f"\n        esperado: {expected}\n        obtenido: {got}")
    )
    return ok


def nz(value):
    """Decimal sin ceros sobrantes ni notación científica (100 -> '100')."""
    return format(D(str(value)).normalize(), "f")


def close(a, b, tol="0.000001"):
    try:
        return abs(D(str(a)) - D(str(b))) <= D(tol)
    except Exception:
        return False


# --- generadores de archivos ficticios ---------------------------------------------------------

HEADER = ["Emisora/Fondo", "Títulos", "Costo promedio", "Precio mercado", "PPP", "Valor mercado",
          "P / M", "% Var. Hist.", "% Var. Dia.", "Imp X Cto", "% Cartera"]  # fmt: skip


def make_xlsx(rows, cash="$0.010", header=True):
    wb = openpyxl.Workbook()
    ws = wb.active
    if header:
        ws.append(["Mercado de Capitales USA"])
        ws.append(HEADER)
        for ticker, qty, avg, price in rows:
            value = D(str(qty)) * D(str(price))
            ws.append(
                [ticker, qty, f"${avg}", f"${price}", "-", f"${value:.2f}", "$0", "0%", "0%", "$0", "1%"]
            )
        ws.append([])
        ws.append(["Liquidez"])
        ws.append(HEADER)
        ws.append(["efectivo", "-", "-", "-", "-", cash, "-", "-", "-", "-", "0.00%"])
    else:
        ws.append(["otra", "cosa"])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def epoch_name(year, month, day, hour=12):
    ms = int(datetime(year, month, day, hour, tzinfo=UTC).timestamp() * 1000)
    return f"App_GBM_Detalle_Portafolio_USA_{ms}.xlsx"


def make_pdf(lines):
    """PDF mínimo de texto monoespaciado (una línea de texto por renglón, espacios conservados)."""

    def esc(text):
        return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    content = ["BT", "/F1 7 Tf", "9 TL", "20 780 Td"]
    for line in lines:
        content.append(f"({esc(line)}) Tj T*")
    content.append("ET")
    stream = "\n".join(content).encode("latin-1")
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 1400 800] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>",
    ]
    out, offsets = b"%PDF-1.4\n", []
    for i, obj in enumerate(objs, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + obj + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return out


def confirmation_pdf(rows):
    """rows: (ticker, 'Buy'|'Sell', time, qty, price, date, commission) en formato m/d/aaaa."""
    lines = [
        "Transaction Confirmation",
        "Symbol  Security  A/CType  Action  Execution Time  Quantity  Price  Trade Date  Settle Date  Capacity",
    ]
    for ticker, action, clock, qty, price, date, commission in rows:
        signed = f"-{qty}" if action == "Sell" else str(qty)
        principal = D(str(qty)) * D(str(price))
        net = principal + D(str(commission)) if action == "Buy" else principal - D(str(commission))
        paren = (lambda x: f"({x:.2f})") if action == "Sell" else (lambda x: f"${x:.2f}")
        lines += [
            f"{ticker}  {ticker} INC COM  M  {action}  {clock}  {signed}  {price}  {date}  {date}  Principal",
            f"Principal Amount  {paren(principal)}", "Interest", f"Commission  ${commission}", "Transaction Fee  $0.00",
            "Other Fees / Credits  $0.00", f"Net Amount  {paren(net)}",
        ]  # fmt: skip
    return make_pdf(lines)


def statement_pdf(rows):
    """rows: ('BUY'|'SELL'|'DIV'|'DIVNRA'|'CDEP', ticker|None, qty, price, amount_text, date)."""
    lines = [
        "Account Statement",
        "ACTIVITY",
        "Trade Date Settle Date Currency Activity Type Symbol / Description Quantity Price Amount",
    ]
    for op, ticker, qty, price, amount, date in rows:
        if op == "CDEP":
            lines.append(f"{date} {date} USD CDEP INSTANT_FUNDING - REF-1 {amount}")
        elif op in ("DIV", "DIVNRA"):
            lines.append(f"{date} {date} USD {op} {ticker} - DETALLE 0 0.00 {amount}")
        else:
            side = "B" if op == "BUY" else "S"
            signed = qty if op == "BUY" else f"-{qty}"
            lines.append(
                f"{date} {date} USD {op} {ticker} - {ticker} INC COM - TRD {ticker} {side} {qty} at {price} Principal. {signed} {price} {amount}"
            )
    return make_pdf(lines)


# --- casos -------------------------------------------------------------------------------------


def new_account(c, name, broker="GBM_USA"):
    status, body = c.post(
        "/api/v1/accounts",
        {"name": f"{name} {uuid.uuid4().hex[:6]}", "broker": broker, "base_currency": "USD"},
    )
    assert status == 201, (status, body)
    return body["id"]


def movements(c, account, **params):
    qs = "&".join(f"{k}={v}" for k, v in {"account": account, "limit": 1000, **params}.items())
    status, body = c.get(f"/api/v1/portfolio/movements?{qs}")
    return status, body


def run_synthetic(c, other):
    # ---------------- BB-01 / BB-02 seguridad ----------------
    anon = Client(c.base)
    paths = ["/api/v1/accounts", "/api/v1/portfolio/dashboard", "/api/v1/portfolio/movements", "/api/v1/portfolio/sales",
             "/api/v1/imports/pending-sales?account=1", "/api/v1/snapshots/1/sync-plan"]  # fmt: skip
    codes = {p: anon.get(p)[0] for p in paths}
    check(
        "BB-01",
        "RF-01",
        "sin sesión todas las rutas piden autenticación",
        True,
        all(v in (401, 403) for v in codes.values()),
        all(v in (401, 403) for v in codes.values()),
    )

    acc = new_account(c, "BB sync")
    f1 = make_xlsx(
        [
            ("AAA", 2.5, "100.00", "110.00"),
            ("BBB", 4, "20.50", "19.00"),
            ("CCC", 1.23456789, "50.00", "55.00"),
        ]
    )
    name1 = epoch_name(2026, 3, 10)

    # ---------------- BB-12 / BB-13 rechazos ----------------
    s_bad, _ = c.upload("/api/v1/imports/positions", [("x.xlsx", b"no es un xlsx")], {"account": acc})
    s_nohdr, _ = c.upload(
        "/api/v1/imports/positions", [(name1, make_xlsx([], header=False))], {"account": acc}
    )
    s_nodate, _ = c.upload("/api/v1/imports/positions", [("reporte.xlsx", f1)], {"account": acc})
    s_naive, _ = c.upload(
        "/api/v1/imports/positions", [("reporte.xlsx", f1)], {"account": acc, "as_of": "2026-03-10T12:00:00"}
    )
    check(
        "BB-12",
        "RF-12",
        "bytes que no son XLSX y XLSX sin encabezado GBM se rechazan",
        (400, 400),
        (s_bad, s_nohdr),
    )
    check("BB-13", "RF-13", "sin fecha y con fecha sin zona se rechazan", (400, 400), (s_nodate, s_naive))

    # ---------------- BB-10 carga ----------------
    st, snap1 = c.upload("/api/v1/imports/positions", [(name1, f1)], {"account": acc})
    lines = {r["ticker"]: r for r in snap1["reconciliation"]} if st == 201 else {}
    check("BB-10", "RF-10", "carga válida responde 201 con 3 líneas", (201, 3), (st, len(lines)))
    check(
        "BB-10",
        "RF-14",
        "CCC conserva 8 decimales exactos",
        "1.23456789",
        nz(lines["CCC"]["reported_quantity"]) if lines else None,
    )
    s_mv, mv = movements(c, acc)
    check(
        "BB-10",
        "RF-10",
        "la carga no escribe movimientos en el libro",
        0,
        mv["count"] if s_mv == 200 else None,
    )

    # ---------------- BB-11 duplicado ----------------
    s_dup, body_dup = c.upload("/api/v1/imports/positions", [(name1, f1)], {"account": acc})
    check(
        "BB-11",
        "RF-11",
        "el mismo archivo se rechaza",
        True,
        s_dup == 400 and "ya fue cargado" in json.dumps(body_dup),
        s_dup == 400 and "ya fue cargado" in json.dumps(body_dup),
    )

    # ---------------- BB-14 conciliación en libro vacío ----------------
    s_rec, rec = c.get(f"/api/v1/snapshots/{snap1['id']}/reconciliation")
    check(
        "BB-14",
        "RF-20",
        "libro vacío: las 3 emisoras faltan en el libro",
        ["falta_en_libro"] * 3,
        [r["status"] for r in rec["reconciliation"]] if s_rec == 200 else None,
    )

    # ---------------- BB-15 plan ----------------
    s_pl, plan = c.get(f"/api/v1/snapshots/{snap1['id']}/sync-plan")
    got = (
        {
            m["ticker"]: (
                m["action"],
                nz(m["quantity"]),
                nz(m["price"]),
                m["new_instrument"],
            )
            for m in plan["moves"]
        }
        if s_pl == 200
        else {}
    )
    exp = {
        "AAA": ("BUY", "2.5", "100", True),
        "BBB": ("BUY", "4", "20.5", True),
        "CCC": ("BUY", "1.23456789", "50", True),
    }
    check("BB-15", "RF-21", "plan = 3 compras con costo reportado y emisoras nuevas", exp, got)
    check("BB-15", "RF-21", "el plan no escribe movimientos", 0, movements(c, acc)[1]["count"])

    # ---------------- BB-16 aplicar ----------------
    s_ap, applied = c.post(f"/api/v1/snapshots/{snap1['id']}/sync")
    mv = movements(c, acc)[1]
    check(
        "BB-16",
        "RF-22",
        "aplicar: 3 movimientos y conciliación sin diferencias",
        (200, 3, {"ok"}),
        (s_ap, mv["count"], {r["status"] for r in applied["reconciliation"]})
        if s_ap == 200
        else (s_ap, None, None),
    )
    check(
        "BB-16",
        "RF-23",
        "los movimientos son estimados y llevan la fecha del reporte",
        ({"SNAPSHOT"}, {"2026-03-10"}),
        ({m["origin"] for m in mv["results"]}, {m["date"][:10] for m in mv["results"]}),
    )
    check(
        "BB-16",
        "RF-51",
        "con movimientos estimados el efectivo no es comparable",
        "no_comparable",
        applied["cash_reconciliation"]["status"] if s_ap == 200 else None,
    )

    # ---------------- BB-17 doble aplicación ----------------
    s_ap2, _ = c.post(f"/api/v1/snapshots/{snap1['id']}/sync")
    check(
        "BB-17",
        "RF-24",
        "aplicar otra vez se rechaza y no duplica",
        (400, 3),
        (s_ap2, movements(c, acc)[1]["count"]),
    )

    # ---------------- BB-18 reporte anterior ----------------
    f_old = make_xlsx([("AAA", 1, "100.00", "110.00")])
    _, snap_old = c.upload("/api/v1/imports/positions", [(epoch_name(2026, 3, 1), f_old)], {"account": acc})
    s_old, body_old = c.get(f"/api/v1/snapshots/{snap_old['id']}/sync-plan")
    check(
        "BB-18",
        "RF-25",
        "un reporte anterior a movimientos registrados no se sincroniza",
        True,
        s_old == 400 and "posteriores" in json.dumps(body_old),
        s_old == 400 and "posteriores" in json.dumps(body_old),
    )

    # ---------------- BB-19 segundo reporte ----------------
    f2 = make_xlsx(
        [("AAA", 3.5, "110.00", "112.00"), ("BBB", 1.5, "20.50", "19.00"), ("DDD", 2, "30.00", "31.00")]
    )
    _, snap2 = c.upload("/api/v1/imports/positions", [(epoch_name(2026, 3, 20), f2)], {"account": acc})
    s_p2, plan2 = c.get(f"/api/v1/snapshots/{snap2['id']}/sync-plan")
    got2 = (
        {m["ticker"]: (m["action"], nz(m["quantity"]), nz(m["price"])) for m in plan2["moves"]}
        if s_p2 == 200
        else {}
    )
    exp2 = {
        "AAA": ("BUY", "1", "135"),
        "BBB": ("SELL", "2.5", "19"),
        "CCC": ("SELL", "1.23456789", "55"),
        "DDD": ("BUY", "2", "30"),
    }
    check("BB-19", "RF-21", "plan del reporte 2: compra AAA, ventas BBB y CCC, emisora nueva DDD", exp2, got2)
    s_a2, applied2 = c.post(f"/api/v1/snapshots/{snap2['id']}/sync")
    check(
        "BB-19",
        "RF-22",
        "al aplicar, cantidades del libro = reporte 2 (sin diferencias)",
        {"ok"},
        {r["status"] for r in applied2["reconciliation"]} if s_a2 == 200 else {s_a2},
    )
    s_pd, pend = c.get(f"/api/v1/imports/pending-sales?account={acc}")
    check(
        "BB-19",
        "RF-22",
        "las bajas quedan explicadas por ventas estimadas del libro",
        {"estimada"},
        {p["status"] for p in pend["pending"]} if s_pd == 200 else None,
    )

    # ---------------- BB-20 ventas y P&L ----------------
    s_sl, sales = c.get("/api/v1/portfolio/sales")
    _, ins_list = c.get("/api/v1/instruments")
    ins_by_name = {
        i["name"]: i["id"] for i in (ins_list if isinstance(ins_list, list) else ins_list.get("results", []))
    }
    mine = {s["instrument"]: s for s in sales if s["account"] == acc} if s_sl == 200 else {}
    bbb, ccc = mine.get(ins_by_name.get("BBB")), mine.get(ins_by_name.get("CCC"))
    if bbb:
        check(
            "BB-20",
            "RF-31",
            "BBB: costo FIFO 51.25, ingreso 47.50, resultado −3.75",
            ("51.25", "47.5", "-3.75"),
            (
                nz(bbb["cost_basis"]),
                nz(bbb["net_proceeds"]),
                nz(bbb["realized_pnl_book"]),
            ),
        )
    else:
        check("BB-20", "RF-31", "existe la venta de BBB", True, False)
    if ccc:
        exp_cost, exp_net = D("1.23456789") * 50, D("1.23456789") * 55
        ok_ccc = (
            close(ccc["cost_basis"], exp_cost)
            and close(ccc["net_proceeds"], exp_net)
            and close(ccc["realized_pnl_book"], exp_net - exp_cost)
        )
        check(
            "BB-20",
            "RF-31",
            "CCC: costo 61.7283945, ingreso 67.90123395, resultado 6.17283945",
            f"{exp_cost}/{exp_net}/{exp_net - exp_cost}",
            f"{ccc['cost_basis']}/{ccc['net_proceeds']}/{ccc['realized_pnl_book']}",
            ok=ok_ccc,
        )
    else:
        check("BB-20", "RF-31", "existe la venta de CCC", True, False)

    # ---------------- BB-21 tolerancia ----------------
    f3 = make_xlsx(
        [
            ("AAA", "3.50000001", "110.00", "112.00"),
            ("BBB", 1.5, "20.50", "19.00"),
            ("DDD", 2, "30.00", "31.00"),
        ]
    )
    _, snap3 = c.upload("/api/v1/imports/positions", [(epoch_name(2026, 3, 25), f3)], {"account": acc})
    s_p3, plan3 = c.get(f"/api/v1/snapshots/{snap3['id']}/sync-plan")
    check(
        "BB-21",
        "RF-27",
        "una diferencia de 1e-8 títulos no genera movimientos",
        [],
        plan3["moves"] if s_p3 == 200 else s_p3,
    )

    run_manual(c, other)
    run_pdf(c)
    return acc


def run_manual(c, other):
    acc = new_account(c, "BB manual")
    s_i, ins = c.post(
        "/api/v1/instruments",
        {
            "asset_class": "STOCK",
            "name": "MAN1",
            "market": "TEST",
            "currency": "USD",
            "quantity_scale": 8,
            "identifiers": [{"kind": "TICKER", "value": "MAN1"}],
        },
    )
    iid = ins["id"]

    def tx(op, qty, price, fees, when):
        return c.post(
            "/api/v1/portfolio/transactions",
            {
                "account": acc,
                "instrument": iid,
                "operation": op,
                "quantity": str(qty),
                "price_per_unit": str(price),
                "fees": str(fees),
                "currency": "USD",
                "executed_at": when,
            },
        )

    # BB-30 validaciones
    ok1 = tx("BUY", 5, 10, 0, "2026-04-01T15:00:00Z")[0]
    bad = [tx("SELL", 99, 10, 0, "2026-04-02T15:00:00Z")[0], tx("BUY", 1, -1, 0, "2026-04-02T15:00:00Z")[0],
           tx("BUY", 0, 10, 0, "2026-04-02T15:00:00Z")[0], tx("BUY", 1, 10, -1, "2026-04-02T15:00:00Z")[0]]  # fmt: skip
    _, mv = movements(c, acc)
    check(
        "BB-30",
        "RF-30",
        "compra válida 201; venta de más, precio −1, cantidad 0 y comisión −1 dan 400",
        (201, [400] * 4, 1),
        (ok1, bad, mv["count"]),
    )

    # BB-31 FIFO con comisiones (cuenta limpia para el instrumento)
    acc2 = new_account(c, "BB fifo")
    s_i2, ins2 = c.post(
        "/api/v1/instruments",
        {
            "asset_class": "STOCK",
            "name": "FIFO1",
            "market": "TEST",
            "currency": "USD",
            "quantity_scale": 8,
            "identifiers": [{"kind": "TICKER", "value": "FIFO1"}],
        },
    )
    iid2 = ins2["id"]

    def tx2(op, qty, price, fees, when):
        return c.post(
            "/api/v1/portfolio/transactions",
            {
                "account": acc2,
                "instrument": iid2,
                "operation": op,
                "quantity": str(qty),
                "price_per_unit": str(price),
                "fees": str(fees),
                "currency": "USD",
                "executed_at": when,
            },
        )

    tx2("BUY", 2, 100, 1, "2026-04-01T15:00:00Z")
    tx2("BUY", 2, 120, 0, "2026-04-02T15:00:00Z")
    s_s, _ = tx2("SELL", 3, 150, 3, "2026-04-10T15:00:00Z")
    _, sales = c.get("/api/v1/portfolio/sales")
    sale = next((s for s in sales if s["account"] == acc2), None)
    got = (
        (
            nz(sale["cost_basis"]),
            nz(sale["net_proceeds"]),
            nz(sale["realized_pnl_book"]),
        )
        if sale
        else None
    )
    check(
        "BB-31",
        "RF-31/32",
        "FIFO: costo 321 (201 + 120), ingreso neto 447, resultado 126",
        ("321", "447", "126"),
        got,
    )
    s_back, body_back = tx2("BUY", 1, 90, 0, "2026-04-05T15:00:00Z")
    check(
        "BB-32",
        "RF-33",
        "no se inserta una compra anterior a una venta ya registrada",
        True,
        s_back == 400 and "posteriores" in json.dumps(body_back),
        s_back == 400 and "posteriores" in json.dumps(body_back),
    )

    # BB-60 movimientos
    s_all, allm = movements(c, acc2)
    dates = [m["date"] for m in allm["results"]]
    check(
        "BB-60",
        "RF-52",
        "movimientos: 3 en orden descendente",
        (3, True),
        (allm["count"], dates == sorted(dates, reverse=True)),
    )
    check(
        "BB-60",
        "RF-52",
        "filtro por tipo SELL devuelve 1; BUY devuelve 2",
        (1, 2),
        (movements(c, acc2, type="SELL")[1]["count"], movements(c, acc2, type="BUY")[1]["count"]),
    )
    check(
        "BB-60",
        "RF-52",
        "paginación: limit=1&offset=2 devuelve 1 de 3",
        (3, 1),
        (lambda b: (b["count"], len(b["results"])))(movements(c, acc2, limit=1, offset=2)[1]),
    )
    check("BB-60", "RF-52", "tipo inválido = 400", 400, movements(c, acc2, type="XYZ")[0])
    check(
        "BB-60",
        "RF-52",
        "filtro por emisora inexistente devuelve 0",
        0,
        movements(c, acc2, ticker="ZZZZ")[1]["count"],
    )

    # BB-02 aislamiento
    if other is not None:
        s1, _ = other.get(f"/api/v1/portfolio/movements?account={acc2}")
        s2, body2 = other.get("/api/v1/portfolio/movements")
        s3, _ = other.post(
            "/api/v1/portfolio/transactions",
            {
                "account": acc2,
                "instrument": iid2,
                "operation": "BUY",
                "quantity": "1",
                "price_per_unit": "1",
                "currency": "USD",
                "executed_at": "2026-05-01T15:00:00Z",
            },
        )
        check(
            "BB-02",
            "RF-02",
            "otro usuario: cuenta ajena 404, sin movimientos propios, no puede escribir",
            (404, 0, 400),
            (s1, body2["count"] if s2 == 200 else s2, s3),
        )
    else:
        print("[----] BB-02 omitido (falta un segundo usuario)")

    # BB-40 CSV
    acc3 = new_account(c, "BB csv")
    s_i3, ins3 = c.post(
        "/api/v1/instruments",
        {
            "asset_class": "STOCK",
            "name": "CSV1",
            "market": "TEST",
            "currency": "USD",
            "quantity_scale": 8,
            "identifiers": [{"kind": "TICKER", "value": "CSV1"}],
        },
    )
    head = "operation,ticker,quantity,price,fees,currency,executed_at,broker_reference,origin\n"
    mala = (
        head
        + "BUY,CSV1,1,10,0,USD,2026-05-01T15:00:00Z,,IMPORT\nBUY,NOEXISTE,1,10,0,USD,2026-05-01T15:00:00Z,,IMPORT\n"
    )
    buena = (
        head
        + "BUY,CSV1,1,10,0,USD,2026-05-01T15:00:00Z,,IMPORT\nBUY,CSV1,2,11,0,USD,2026-05-02T15:00:00Z,,IMPORT\n"
    )
    s_m, b_m = c.upload("/api/v1/imports", [("mala.csv", mala.encode())], {"account": acc3})
    s_c, _ = c.post(f"/api/v1/imports/{b_m['id']}/confirm")
    s_g, b_g = c.upload("/api/v1/imports", [("buena.csv", buena.encode())], {"account": acc3})
    s_cg, r_cg = c.post(f"/api/v1/imports/{b_g['id']}/confirm")
    s_r, _ = c.upload("/api/v1/imports", [("buena.csv", buena.encode())], {"account": acc3})
    n_after = movements(c, acc3)[1]["count"]
    check(
        "BB-40",
        "RF-44",
        "CSV inválido bloquea; CSV corregido crea 2; reimportar el mismo archivo se rechaza",
        (201, 400, 201, 200, 2, 400),
        (s_m, s_c, s_g, s_cg, r_cg["result"]["created"] if s_cg == 200 else None, s_r),
    )
    check("BB-40", "RF-44", "tras todo el flujo hay exactamente 2 movimientos", 2, n_after)


def run_pdf(c):
    acc = new_account(c, "BB pdf")

    def review(files):
        return c.upload("/api/v1/imports/drivewealth", files, {"account": acc}, field="files")

    conf_buy = confirmation_pdf([("EFX", "Buy", "10:15:00 AM", "0.5", "100", "3/12/2026", "0.50")])
    stmt_same = statement_pdf([("BUY", "EFX", "0.5", "100", "(50.50)", "03/12/2026")])
    s, b = review([("confirmacion.pdf", conf_buy), ("estado.pdf", stmt_same)])
    rows = b["rows"] if s == 201 else []
    trades = [r for r in rows if r["data"]["kind"] == "TRADE"]
    check(
        "BB-51",
        "RF-42",
        "la misma compra en confirmación y estado produce 1 evento (el de la confirmación)",
        (1, "confirmation"),
        (len(trades), trades[0]["data"]["source"] if trades else None),
    )
    check("BB-50", "RF-40", "la vista previa no escribe en el libro", 0, movements(c, acc)[1]["count"])
    check(
        "BB-55",
        "RF-45",
        "los documentos se reportan por separado",
        2,
        len(b["documents"]) if s == 201 else None,
    )

    # BB-52 ejecuciones idénticas
    acc_i = new_account(c, "BB ident")
    ident = confirmation_pdf([("IDN", "Sell", "10:00:00 AM", "1", "20.00", "1/15/2026", "0.00")] * 3)
    s_i, b_i = c.upload(
        "/api/v1/imports/drivewealth", [("ident.pdf", ident)], {"account": acc_i}, field="files"
    )
    refs = [r["data"]["reference"] for r in b_i["rows"]] if s_i == 201 else []
    check(
        "BB-52",
        "RF-42",
        "3 ejecuciones idénticas = 3 eventos con referencias distintas",
        (3, 3),
        (len(refs), len(set(refs))),
    )

    # BB-53 comisiones derivadas
    acc_f = new_account(c, "BB fee")
    fees_pdf = statement_pdf([("BUY", "FEE", "0.5", "100", "(50.43)", "03/12/2026"), ("SELL", "FEE", "0.5", "100", "49.60", "03/13/2026"),
                              ("BUY", "FEE", "1", "100", "(99.99)", "03/14/2026")])  # fmt: skip
    s_f, b_f = c.upload(
        "/api/v1/imports/drivewealth", [("fees.pdf", fees_pdf)], {"account": acc_f}, field="files"
    )
    fees = {r["data"]["trade_date"]: r["data"]["fees"] for r in b_f["rows"]} if s_f == 201 else {}
    check(
        "BB-53",
        "RF-43",
        "comisión derivada del importe: 0.43, 0.40 y 0 (nunca negativa)",
        ("0.43", "0.4", "0"),
        tuple(nz(fees.get(d)) if fees.get(d) else None for d in ("2026-03-12", "2026-03-13", "2026-03-14")),
    )

    # BB-55 ilegible
    s_x, b_x = review([("roto.pdf", b"%PDF-1.4 esto no es un pdf"), ("conf2.pdf", conf_buy)])
    errs = [d.get("error") is not None for d in b_x["documents"]] if s_x == 201 else None
    check(
        "BB-55",
        "RF-45",
        "un PDF ilegible se reporta sin impedir el válido",
        (True, False),
        tuple(errs) if errs else errs,
    )

    # BB-54 confirmar
    s_ok, r_ok = c.post(f"/api/v1/imports/{b['id']}/confirm")
    n = movements(c, acc)[1]["count"]
    check(
        "BB-54",
        "RF-44",
        "confirmar anexa 1 operación",
        (200, 1, 1),
        (s_ok, r_ok["result"]["created"] if s_ok == 200 else None, n),
    )
    s_re, b_re = review([("confirmacion.pdf", conf_buy), ("estado.pdf", stmt_same)])
    check(
        "BB-54",
        "RF-44",
        "reanexar el mismo conjunto se rechaza y no duplica",
        (400, 1),
        (s_re, movements(c, acc)[1]["count"]),
    )

    # BB-70 efectivo y BB-56 apertura
    acc_e = new_account(c, "BB efectivo")
    cash_pdf = statement_pdf([("CDEP", None, 0, 0, "1000.00", "03/01/2026"), ("BUY", "EFX", "2", "100", "(200.50)", "03/12/2026"),
                              ("SELL", "EFX", "1", "120", "119.50", "03/13/2026"), ("DIV", "EFX", 0, 0, "3.00", "03/14/2026"),
                              ("DIVNRA", "EFX", 0, 0, "(0.90)", "03/14/2026")])  # fmt: skip
    s_e, b_e = c.upload(
        "/api/v1/imports/drivewealth", [("efectivo.pdf", cash_pdf)], {"account": acc_e}, field="files"
    )
    s_ce, r_ce = c.post(f"/api/v1/imports/{b_e['id']}/confirm")
    check(
        "BB-70",
        "RF-44",
        "se anexan 2 operaciones y 3 eventos de efectivo",
        (200, 2, 3),
        (s_ce, r_ce["result"]["created"], r_ce["result"]["cash_events"])
        if s_ce == 200
        else (s_ce, None, None),
    )
    _, mv_e = movements(c, acc_e)
    cash_sum = sum(D(m["amount"]) for m in mv_e["results"])
    check(
        "BB-70",
        "RF-50",
        "efectivo del libro = 921.10 (1000 − 200.50 + 119.50 + 3 − 0.90)",
        "921.1",
        nz(cash_sum),
    )
    xl = make_xlsx([("EFX", 1, "100.25", "120.00")], cash="$921.10")
    _, sn = c.upload("/api/v1/imports/positions", [(epoch_name(2026, 3, 20), xl)], {"account": acc_e})
    check(
        "BB-70",
        "RF-50/51",
        "con libro completo el efectivo se concilia: coincide",
        "ok",
        sn["cash_reconciliation"]["status"],
    )
    xl_bad = make_xlsx([("EFX", 1, "100.25", "120.00")], cash="$55.00")
    _, sn2 = c.upload("/api/v1/imports/positions", [(epoch_name(2026, 3, 22), xl_bad)], {"account": acc_e})
    check(
        "BB-70",
        "RF-50",
        "con otro efectivo reportado se marca diferencia",
        "diferencia",
        sn2["cash_reconciliation"]["status"],
    )

    # BB-56 apertura: lo anterior queda cubierto
    acc_a = new_account(c, "BB apertura")
    xo = make_xlsx([("OPN", 2, "10.00", "11.00")])
    _, so = c.upload("/api/v1/imports/positions", [(epoch_name(2026, 3, 10), xo)], {"account": acc_a})
    c.post(f"/api/v1/snapshots/{so['id']}/opening-balances")
    pdf_o = confirmation_pdf(
        [
            ("OPN", "Buy", "10:00:00 AM", "1", "9", "2/1/2026", "0.00"),
            ("OPN", "Buy", "10:00:00 AM", "1", "12", "4/1/2026", "0.00"),
        ]
    )
    s_o, b_o = c.upload(
        "/api/v1/imports/drivewealth", [("apertura.pdf", pdf_o)], {"account": acc_a}, field="files"
    )
    by_date = {r["data"]["trade_date"]: r["status"] for r in b_o["rows"]} if s_o == 201 else {}
    check(
        "BB-56",
        "RF-46",
        "con apertura del 10-mar: la compra de febrero queda cubierta y la de abril se anexará",
        {"2026-02-01": "COVERED", "2026-04-01": "VALID"},
        by_date,
    )
    c.post(f"/api/v1/imports/{b_o['id']}/confirm")
    _, mv_o = movements(c, acc_a)
    check(
        "BB-56",
        "RF-46",
        "tras anexar, la posición suma la apertura (2) + abril (1) = 3, no 4",
        "3",
        nz(sum(D(m["quantity"]) for m in mv_o["results"] if m["type"] == "BUY")),
    )


# --- datos reales (opcional) -------------------------------------------------------------------


def xlsx_quantities(path):
    """Oráculo independiente: cantidades del XLSX leídas directamente con openpyxl."""
    ws = openpyxl.load_workbook(path, data_only=True).worksheets[0]
    out, in_cash = {}, False
    for row in ws.iter_rows(values_only=True):
        first = str(row[0] or "").strip()
        if first.lower() == "liquidez":
            in_cash = True
        if in_cash or not first or first.lower() in ("emisora/fondo", "mercado de capitales usa"):
            continue
        if row[1] not in (None, "", "-"):
            out[first.upper()] = D(str(row[1]))
    return out


def book_positions(c, acc):
    _, rows = c.get(f"/api/v1/portfolio/positions?account={acc}")
    return {r["instrument_name"].upper(): D(r["quantity"]) for r in rows if D(r["quantity"]) > 0}


def run_real(c, pdf_dir, xlsx):
    print("== Datos reales ==")
    _, accs = c.get("/api/v1/accounts")
    accs = accs if isinstance(accs, list) else accs.get("results", [])
    gbm = next((a for a in accs if a["broker"] == "GBM_USA"), None)
    if gbm is None:
        print("Sin cuenta GBM; se omite.")
        return
    acc = gbm["id"]
    expected = xlsx_quantities(xlsx) if xlsx else None
    before = book_positions(c, acc)
    n0 = movements(c, acc)[1]["count"]
    print(f"Antes: {len(before)} posiciones, {n0} movimientos")
    if xlsx:
        s_u, snap = c.upload(
            "/api/v1/imports/positions", [(Path(xlsx).name, Path(xlsx).read_bytes())], {"account": acc}
        )
        check(
            "REAL-01",
            "RF-10",
            "el XLSX real se carga (201) con tantas líneas como emisoras",
            (201, len(expected)),
            (
                s_u,
                len([r for r in snap["reconciliation"] if r["status"] != "falta_en_reporte"])
                if s_u == 201
                else None,
            ),
        )
        if s_u == 201:
            s_p, plan = c.get(f"/api/v1/snapshots/{snap['id']}/sync-plan")
            moves = plan["moves"] if s_p == 200 else []
            exp_moves = {
                t: (expected.get(t, D(0)) - before.get(t, D(0)))
                for t in set(expected) | set(before)
                if abs(expected.get(t, D(0)) - before.get(t, D(0))) > D("0.00000001")
            }
            got_moves = {
                m["ticker"]: (D(m["quantity"]) if m["action"] == "BUY" else -D(m["quantity"])) for m in moves
            }
            check(
                "REAL-02",
                "RF-21",
                "el plan = diferencia exacta entre el XLSX y el libro (por emisora)",
                {k: nz(v) for k, v in sorted(exp_moves.items())},
                {k: nz(v) for k, v in sorted(got_moves.items())},
            )
            check("REAL-02", "RF-21", "el plan no escribió movimientos", n0, movements(c, acc)[1]["count"])
            s_a, ap = c.post(f"/api/v1/snapshots/{snap['id']}/sync")
            check("REAL-03", "RF-22", "aplicar responde 200", 200, s_a)
            after = book_positions(c, acc)
            check(
                "REAL-03",
                "RF-22",
                "posiciones del libro = cantidades del XLSX (todas las emisoras)",
                {k: nz(v) for k, v in sorted(expected.items())},
                {k: nz(v) for k, v in sorted(after.items())},
            )
    if pdf_dir:
        files = [(p.name, p.read_bytes()) for p in sorted(Path(pdf_dir).glob("*.pdf"))]
        s_r, batch = c.upload("/api/v1/imports/drivewealth", files, {"account": acc}, field="files")
        check(
            "REAL-04",
            "RF-40",
            "la vista previa de los PDF responde 201 y no escribe en el libro",
            (201, movements(c, acc)[1]["count"]),
            (s_r, movements(c, acc)[1]["count"]),
        )
        if s_r == 201:
            docs = batch["documents"]
            print(
                f"  Documentos: {len(files)} subidos; ilegibles: {[d['name'] for d in docs if 'error' in d]}; repetidos: {[d['name'] for d in docs if 'duplicate_of' in d]}"
            )
            print(f"  Resumen por estado: {batch['summary']}")
            n_pre = movements(c, acc)[1]["count"]
            s_c, res = c.post(f"/api/v1/imports/{batch['id']}/confirm")
            r = res["result"] if s_c == 200 else {}
            print(f"  Confirmación: {s_c} {r}")
            _, mv = movements(c, acc)
            cash = sum(
                1
                for m in mv["results"]
                if m["type"] in ("DEPOSIT", "DIVIDEND", "WITHHOLDING", "WITHDRAWAL")
                and m["origin"] == "IMPORT"
            )
            check(
                "REAL-05",
                "RF-44",
                "movimientos nuevos = operaciones + eventos de efectivo informados",
                (r.get("created", 0) + r.get("cash_events", 0)),
                mv["count"] - n_pre,
            )
            check(
                "REAL-05",
                "RF-44",
                "eventos de efectivo en el historial = los informados",
                r.get("cash_events", 0),
                cash,
            )
            if expected:
                check(
                    "REAL-06",
                    "RF-46",
                    "tras anexar los PDF, las posiciones siguen = XLSX (lo histórico no se suma otra vez)",
                    {k: nz(v) for k, v in sorted(expected.items())},
                    {k: nz(v) for k, v in sorted(book_positions(c, acc).items())},
                )
            s_r2, _ = c.upload("/api/v1/imports/drivewealth", files, {"account": acc}, field="files")
            check("REAL-07", "RF-44", "reanexar los mismos PDF se rechaza", 400, s_r2)
            sells = [m for m in mv["results"] if m["type"] == "SELL" and m["origin"] == "IMPORT"]
            neg = [
                m
                for m in mv["results"]
                if m["type"] in ("BUY", "SELL") and (D(m["quantity"]) <= 0 or D(m["price"]) < 0)
            ]
            check("REAL-08", "RF-30", "ninguna operación tiene cantidad ≤ 0 ni precio negativo", 0, len(neg))
            s_s, sales = c.get("/api/v1/portfolio/sales")
            print(f"  Ventas registradas: {len(sales) if s_s == 200 else s_s} (de PDF: {len(sells)})")
    print(f"Después: {len(book_positions(c, acc))} posiciones, {movements(c, acc)[1]['count']} movimientos")


# --- orquestación ------------------------------------------------------------------------------


def write_report(path):
    ok = sum(r["ok"] for r in RESULTS)
    lines = [f"# Resultado de la corrida de caja negra ({datetime.now(UTC):%Y-%m-%d %H:%M} UTC)", "",
             f"Casos: {len(RESULTS)} · Aprobados: {ok} · Fallidos: {len(RESULTS) - ok}", "",
             "| Caso | Regla | Verificación | Esperado | Obtenido | Resultado |", "|---|---|---|---|---|---|"]  # fmt: skip
    for r in RESULTS:
        cells = [r["case"], r["rule"], r["what"], r["expected"], r["got"], "✅" if r["ok"] else "❌"]
        lines.append(
            "| " + " | ".join(str(x).replace("|", "\\|").replace("\n", " ")[:160] for x in cells) + " |"
        )
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")


def spawn(port):
    db = Path(tempfile.gettempdir()) / f"asi-blackbox-{uuid.uuid4().hex[:6]}.sqlite3"
    env = {
        **os.environ,
        "SQLITE_PATH": str(db),
        "DJANGO_DEBUG": "true",
        "DJANGO_CSRF_TRUSTED_ORIGINS": f"http://localhost:{port}",
    }
    py = sys.executable
    subprocess.run(
        [py, "manage.py", "migrate", "--noinput"], cwd=BACKEND, env=env, check=True, stdout=subprocess.DEVNULL
    )
    users = {}
    for name in ("bb_uno", "bb_dos"):
        password = secrets.token_urlsafe(18)
        users[name] = password
        code = f"from django.contrib.auth import get_user_model as g; g().objects.create_user('{name}', password='{password}')"
        subprocess.run(
            [py, "manage.py", "shell", "-c", code],
            cwd=BACKEND,
            env=env,
            check=True,
            stdout=subprocess.DEVNULL,
        )
    proc = subprocess.Popen(
        [py, "manage.py", "runserver", str(port), "--noreload"],
        cwd=BACKEND,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    base = f"http://127.0.0.1:{port}"
    for _ in range(60):
        try:
            if urllib.request.urlopen(base + "/api/v1/health", timeout=2).status == 200:
                break
        except Exception:
            time.sleep(1)
    else:
        proc.kill()
        raise SystemExit("El backend temporal no arrancó.")
    return proc, base, users, db


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--spawn", action="store_true")
    ap.add_argument("--base")
    ap.add_argument("--user")
    ap.add_argument("--real-pdf-dir")
    ap.add_argument("--real-xlsx")
    ap.add_argument("--report")
    ap.add_argument("--port", type=int, default=8020)
    args = ap.parse_args()
    proc = db = None
    try:
        if args.spawn:
            proc, base, users, db = spawn(args.port)
            c, other = Client(base), Client(base)
            c.login("bb_uno", users["bb_uno"])
            other.login("bb_dos", users["bb_dos"])
            run_synthetic(c, other)
        else:
            if not args.base or not args.user or not os.environ.get("BB_PASS"):
                raise SystemExit("Usa --spawn, o --base y --user con la contraseña en BB_PASS.")
            c = Client(args.base)
            c.login(args.user, os.environ["BB_PASS"])
            if not (args.real_pdf_dir or args.real_xlsx):
                run_synthetic(c, None)
            else:
                run_real(c, args.real_pdf_dir, args.real_xlsx)
    finally:
        if proc:
            proc.kill()
        if db:
            for suffix in ("", "-journal"):
                Path(str(db) + suffix).unlink(missing_ok=True)
    ok = sum(r["ok"] for r in RESULTS)
    print(f"\n== {ok}/{len(RESULTS)} casos aprobados ==")
    if args.report:
        write_report(args.report)
    sys.exit(0 if ok == len(RESULTS) else 1)


if __name__ == "__main__":
    main()
