// Flujo de anexión (XLSX -> libro, PDF -> libro) y vista Movimientos. Las respuestas del servidor se simulan con
// page.route para no mutar la base compartida; la lógica real está cubierta por pytest.
import { expect, test } from "@playwright/test";
import { login, watchErrors } from "./helpers.mjs";

const XLSX = { name: "reporte.xlsx", mimeType: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", buffer: Buffer.from("simulado") };

test("el XLSX muestra diferencias sin crear movimientos", async ({ page }) => {
  const errors = watchErrors(page);
  const result = {
    id: 901, account: 1, as_of: "2026-11-28T23:30:18Z", synced_at: null, cash: "0.01", summary: { ok: 1, diferencia: 1 },
    cash_reconciliation: { status: "no_comparable", reported: "0.01", ledger: "0", ledger_complete: false, reason: "El libro tiene saldo de apertura." },
    reconciliation: [{ ticker: "AAA", reported_quantity: "3", ledger_quantity: "1", quantity_diff: "2", status: "diferencia" }],
  };
  await page.route("**/api/v1/imports/positions", (route) => route.fulfill({ status: 201, json: result }));
  let applied = false;
  await page.route("**/api/v1/snapshots/901/sync", (route) => {
    applied = true;
    route.fulfill({ status: 400, json: {} });
  });
  await login(page);
  await page.getByRole("button", { name: "Importar y exportar GBM" }).click();
  await page.getByLabel("Archivo XLSX").setInputFiles(XLSX);
  await page.getByRole("button", { name: "Cargar y comparar" }).click();
  await expect(page.getByRole("heading", { name: "Resultado de la conciliación" })).toBeVisible();
  await expect(page.getByText("La carga no crea movimientos en el libro.")).toBeVisible();
  await expect(page.getByRole("row", { name: /AAA.*3.*1.*2.*Diferencia/ })).toBeVisible();
  await expect(page.getByRole("button", { name: /Aplicar.*movimiento/ })).toHaveCount(0);
  expect(applied).toBe(false);
  expect(errors.filter((e) => !e.includes("40"))).toEqual([]);
});

test("los PDF se revisan, se filtran por estado y se anexan al libro", async ({ page }) => {
  const errors = watchErrors(page);
  const row = (n, status, op, ticker, extra = {}) => ({
    row: n, ticker: ticker ?? "", status,
    errors: status === "COVERED" ? ["Ya incluida en el saldo de apertura del 2026-11-13: no se anexa."] : [],
    data: { kind: ["DIV", "DIVNRA", "CDEP"].includes(op) ? "CASH" : "TRADE", operation: op, ticker, quantity: "1", price: "10", fees: "0.05", amount: "10.05", trade_date: "2026-11-20", time_inferred: false, ...extra },
  });
  const batch = {
    id: 55, status: "PREVIEW", summary: { VALID: 2, COVERED: 1 },
    documents: [
      { name: "estado.pdf", sha256: "a", type: "statement", rows: 3, warnings: 0 },
      { name: "copia.pdf", sha256: "a", duplicate_of: "estado.pdf" },
      { name: "raro.pdf", sha256: "b", error: "No es un PDF de DriveWealth." },
    ],
    rows: [row(2, "VALID", "BUY", "AAA"), row(3, "VALID", "CDEP", null, { amount: "300" }), row(4, "COVERED", "BUY", "BBB")],
  };
  await page.route("**/api/v1/imports/drivewealth", (route) => route.fulfill({ status: 201, json: batch }));
  let confirmed = false;
  await page.route("**/api/v1/imports/55/confirm", (route) => {
    confirmed = true;
    route.fulfill({ json: { result: { created: 1, cash_events: 1, replaced: 0, covered: 1, linked: 0, skipped_duplicates: 0 }, batch: { id: 55, status: "CONFIRMED" } } });
  });
  await login(page);
  await page.getByRole("button", { name: "Importar y exportar GBM" }).click();
  await expect(page.getByLabel("Cuenta GBM")).toHaveValue(/.+/);
  await page.getByLabel("Archivos PDF").setInputFiles([{ name: "estado.pdf", mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.4") }]);
  await page.getByRole("button", { name: "Revisar PDF" }).click();
  await expect(page.getByText("no se pudo leer (No es un PDF de DriveWealth.)")).toBeVisible();
  await expect(page.getByText("idéntico a otro de la selección")).toBeVisible();
  await expect(page.getByRole("row", { name: /Compra AAA/ })).toBeVisible();
  await expect(page.getByRole("row", { name: /Depósito/ })).toBeVisible();
  await expect(page.getByRole("rowheader", { name: "BBB" })).toHaveCount(0);
  await page.getByLabel("Mostrar").selectOption("COVERED");
  await expect(page.getByRole("rowheader", { name: "BBB" })).toBeVisible();
  await expect(page.getByText("Ya incluida en el saldo de apertura")).toBeVisible();
  await page.getByRole("button", { name: "Anexar 2 eventos al libro" }).click();
  await expect(page.getByText(/Anexado: 1 operación y 1 movimiento de efectivo/)).toBeVisible();
  expect(confirmed).toBe(true);
  expect(errors.filter((e) => !e.includes("40"))).toEqual([]);
});

test("Movimientos muestra el historial, filtra por tipo y rechaza un tipo inválido", async ({ page }) => {
  const errors = watchErrors(page);
  await login(page);
  await page.goto("/movimientos");
  await expect(page.getByRole("heading", { name: "Movimientos", level: 1 })).toBeVisible();
  await expect(page.getByRole("table", { name: "Historial de movimientos" }).or(page.getByRole("heading", { name: "Sin movimientos" }))).toBeVisible();
  await expect(page.getByText(/movimientos · importes en USD/)).toBeVisible();
  await page.getByLabel("Tipo").selectOption("DEPOSIT");
  await expect(page.getByRole("heading", { name: "Ningún movimiento coincide" })).toBeVisible();
  await page.getByRole("button", { name: "Quitar filtros" }).click();
  await expect(page.getByRole("table", { name: "Historial de movimientos" })).toBeVisible();
  await page.getByLabel("Emisora").fill("aaa");
  await page.getByRole("button", { name: "Buscar" }).click();
  await expect(page.getByRole("rowheader", { name: "BBB", exact: true })).toHaveCount(0);
  await expect(page.getByRole("rowheader", { name: "AAA", exact: true }).first()).toBeVisible();
  const bad = await page.request.get("/api/v1/portfolio/movements?type=XYZ");
  expect(bad.status()).toBe(400);
  expect(errors.filter((e) => !e.includes("400"))).toEqual([]);
});

test("Movimientos marca lo estimado y lo revertido", async ({ page }) => {
  await page.route("**/api/v1/portfolio/movements**", (route) => route.fulfill({
    json: {
      count: 3,
      results: [
        { id: "S1", type: "SPLIT", account: 1, ticker: "CCC", instrument_name: "CCC", date: "2026-11-29T14:00:00Z", quantity: "2", price: null, fees: null, amount: null, currency: null, origin: "MANUAL", estimated: false, status: "CONFIRMED", reference: "" },
        { id: "T2", type: "BUY", account: 1, ticker: "AAA", instrument_name: "AAA", date: "2026-11-28T23:30:00Z", quantity: "2.500000", price: "130.1234", fees: "0", amount: "-325.31", currency: "USD", origin: "SNAPSHOT", estimated: true, status: "CONFIRMED", reference: "" },
        { id: "C1", type: "DIVIDEND", account: 1, ticker: "AAA", instrument_name: "AAA", date: "2026-11-01T17:00:00Z", quantity: null, price: null, fees: null, amount: "2", currency: "USD", origin: "IMPORT", estimated: false, status: "REVERSED", reference: "DW-1" },
      ],
    },
  }));
  await login(page);
  await page.goto("/movimientos");
  await expect(page.getByText("Estimado", { exact: true })).toBeVisible();
  await expect(page.getByText("Revertido", { exact: true })).toBeVisible();
  await expect(page.getByText("3 movimientos · importes en USD")).toBeVisible();
  await expect(page.getByText(/Los marcados como estimados/)).toBeVisible();
  // Una compra no se pinta como pérdida: el efectivo lleva signo, no color.
  const buy = page.getByRole("row", { name: /AAA 2\.5 \$130\.1234/ });
  await expect(buy).toContainText("−$325.31");
  await expect(buy.locator(".neg, .pos")).toHaveCount(0);
  // La razón de un split no se confunde con títulos.
  await expect(page.getByRole("row", { name: /CCC/ })).toContainText("×2");
  // Lo revertido ya no ofrece revertirse otra vez.
  await expect(page.getByRole("button", { name: /^Revertir/ })).toHaveCount(2);
});

test("Movimientos muestra los pesos con el FIX de su día y dice cuándo falta", async ({ page }) => {
  const row = (id, date, extra) => ({ id, type: "BUY", account: 1, ticker: id, instrument_name: id, date, quantity: "1", price: "100", fees: "0.25", amount: "-100.25", currency: "USD", origin: "IMPORT", estimated: false, status: "CONFIRMED", reference: "", ...extra });
  await page.route("**/api/v1/portfolio/movements**", (route) => route.fulfill({ json: { count: 3, results: [
    row("AAA", "2026-11-28T18:00:00Z", { fx_rate: "18.5", fx_date: "2026-11-27", amount_mxn: "-1854.63" }),
    row("BBB", "2026-11-27T18:00:00Z", { fx_rate: "18.5", fx_date: "2026-11-27", amount_mxn: "-1854.63" }),
    row("CCC", "2026-11-26T18:00:00Z", { fx_rate: null, fx_date: null, amount_mxn: null }),
  ] } }));
  await login(page);
  await page.goto("/movimientos");
  await expect(page.getByText(/no el tipo de cambio que te aplicó el broker/)).toBeVisible();
  const line = (name) => page.getByRole("row").filter({ has: page.getByRole("rowheader", { name, exact: true }) });
  await expect(line("AAA")).toContainText("−$1,854.63FIX 18.5000 del 27 nov");
  await expect(line("BBB")).toContainText("−$1,854.63FIX 18.5000");
  await expect(line("BBB")).not.toContainText("del 27 nov");
  await expect(line("CCC")).toContainText("Sin FIX guardado");
  for (const width of [1280, 390, 320]) {
    await page.setViewportSize({ width, height: 844 });
    await expect(line("AAA").getByText("FIX 18.5000 del 27 nov").filter({ visible: true })).toHaveCount(1);
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
    expect(await page.locator(".movements .tablewrap").evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
  }
});

test("el historial PDF cubierto no se suma ni se puede revertir", async ({ page }) => {
  await page.route("**/api/v1/portfolio/movements**", (route) => route.fulfill({
    json: { count: 2, results: [
      { id: "P1", type: "BUY", account: 1, ticker: "AAA", date: "2026-11-01T17:00:00Z", quantity: "1", price: "10", fees: "0", amount: null, currency: "USD", origin: "PDF_COVERED", historical: true, time_inferred: true, status: "COVERED" },
      { id: "T1", type: "BUY", account: 1, ticker: "BBB", date: "2026-11-02T17:00:00Z", quantity: "2", price: "12", fees: "0", amount: null, currency: "USD", origin: "OPENING", status: "CONFIRMED" },
    ] },
  }));
  await login(page);
  await page.goto("/movimientos");
  const covered = page.getByRole("row", { name: /AAA/ });
  await expect(covered).toContainText("PDF · no sumado al libro");
  await expect(covered).toContainText("Hora inferida");
  await expect(covered.getByRole("button", { name: /Revertir/ })).toHaveCount(0);
  await expect(page.getByRole("row", { name: /BBB/ })).toContainText("Saldo de apertura");
});

test("Movimientos cabe en el celular con fecha, títulos y origen a la vista", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await login(page);
  await page.goto("/movimientos");
  const wrap = page.locator(".movements .tablewrap");
  await expect(wrap).toBeVisible();
  expect(await wrap.evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(0);
  const row = page.getByRole("row", { name: /Venta/ }).first();
  await expect(row.getByText(/\d{4}$/).filter({ visible: true }).first()).toBeVisible();
  await expect(row.getByText(/ × /).filter({ visible: true })).toBeVisible();
});

test("Movimientos permite capturar, evita duplicados y revierte (base temporal)", async ({ page }) => {
  await login(page);
  await page.goto("/movimientos");
  await page.getByRole("button", { name: "Capturar movimiento" }).click();
  const form = page.getByRole("form", { name: "Capturar movimiento" });
  const fill = async () => {
    await form.getByRole("combobox", { name: /^Movimiento/ }).selectOption("DEPOSIT");
    await form.getByLabel("Fecha").fill("2026-03-02");
    await form.getByLabel("Importe (USD)").fill("123.45");
    await form.getByRole("button", { name: "Guardar movimiento" }).click();
  };
  await fill();
  await expect(form.getByRole("status")).toContainText("Movimiento registrado en el libro: depósito.");
  await fill();
  await expect(form.getByRole("alert")).toContainText("Ya existe un movimiento igual");
  const revert = page.getByRole("button", { name: /^Revertir Depósito/ }).first();
  const dialog = page.getByRole("dialog", { name: "¿Revertir este movimiento?" });
  await revert.click();
  await expect(dialog).toContainText("+$123.45 USD");
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
  await expect(revert).toBeFocused();
  // Si el servidor lo rechaza, el motivo queda a la vista y se puede reintentar.
  await page.route("**/movements/*/reverse", (route) => route.fulfill({ status: 400, json: { detail: "Motivo de prueba." } }));
  await revert.click();
  await dialog.getByRole("button", { name: "Revertir" }).click();
  await expect(dialog.getByRole("alert")).toContainText("No se pudo revertir: Motivo de prueba.");
  await page.unroute("**/movements/*/reverse");
  await dialog.getByRole("button", { name: "Revertir" }).click();
  await expect(dialog).toHaveCount(0);
  await expect(page.getByText("Revertido", { exact: true }).first()).toBeVisible();
});

test("Movimientos pide confirmar un precio lejano al cierre", async ({ page }) => {
  await login(page);
  await page.goto("/movimientos");
  await page.getByRole("button", { name: "Capturar movimiento" }).click();
  const form = page.getByRole("form", { name: "Capturar movimiento" });
  const sent = [];
  await page.route("**/movements/new", (route) => {
    const body = route.request().postDataJSON();
    sent.push(body);
    return body.confirm_price
      ? route.fulfill({ status: 201, json: { id: "T999" } })
      : route.fulfill({ status: 400, json: { detail: "El precio está muy lejos del cierre.", code: "far_price" } });
  });
  const confirm = form.getByLabel("El precio es correcto");
  const save = form.getByRole("button", { name: "Guardar movimiento" });
  await form.getByLabel("Fecha").fill("2026-03-02");
  await form.getByLabel("Símbolo").fill("AAA");
  await form.getByLabel("Títulos").fill("1");
  await form.getByLabel("Precio (USD)").fill("1000");
  await expect(confirm).toHaveCount(0);
  await save.click();
  await expect(form.getByRole("alert")).toContainText("muy lejos del cierre");
  await expect(confirm).not.toBeChecked();
  await confirm.check();
  await form.getByLabel("Precio (USD)").fill("2000"); // otro precio: hay que volver a confirmarlo
  await expect(confirm).toHaveCount(0);
  await save.click();
  await confirm.check();
  await save.click();
  await expect(form.getByRole("status")).toContainText("Movimiento registrado en el libro: compra.");
  await expect(confirm).toHaveCount(0);
  expect(sent.map((b) => Boolean(b.confirm_price))).toEqual([false, false, true]);
});

test("ajustar el libro muestra el plan y exige confirmarlo", async ({ page }) => {
  const errors = watchErrors(page);
  const move = { ticker: "AAA", action: "BUY", quantity: "2", price: "10", price_basis: "costo promedio reportado", blocked: null };
  const plan = { snapshot: 901, as_of: "2026-11-28T23:30:18Z", matches: false, moves: [move], token: "huella", reason: null };
  let sent = null;
  await page.route(/\/api\/v1\/imports\/positions\?/, (route) => route.fulfill({ json: sent ? { ...plan, matches: true, moves: [], token: null } : plan }));
  await page.route("**/api/v1/snapshots/901/sync", (route) => {
    sent = route.request().postDataJSON();
    route.fulfill({ json: { created: 1, backup: "copia.sqlite3" } });
  });
  await login(page);
  await page.getByRole("button", { name: "Importar y exportar GBM" }).click();
  const panel = page.getByRole("region", { name: "Ajustar el libro al reporte" });
  await expect(panel.getByRole("row", { name: /AAA.*Compra.*costo promedio/ })).toBeVisible();
  const apply = panel.getByRole("button", { name: /Aplicar 1 movimiento/ });
  await expect(apply).toBeDisabled();
  await panel.getByRole("checkbox").check();
  await apply.click();
  await expect(panel).toContainText("copia.sqlite3");
  await expect(panel).toContainText("coinciden con el reporte");
  expect(sent).toEqual({ token: "huella" });
  expect(errors).toEqual([]);
});

test("enlazar a mano la operación que explica un cambio entre reportes", async ({ page }) => {
  const errors = watchErrors(page);
  const sale = { transaction: 77, executed_at: "2026-11-20T15:00:00Z", quantity: "3", price: "12.5" };
  const item = {
    id: "1:2:AAA", side: "SELL", ticker: "AAA", quantity: "3", remaining: "3", kind: "parcial", status: "pendiente_revision",
    previous_as_of: "2026-11-10T18:00:00Z", current_as_of: "2026-11-13T18:00:00Z", links: [], candidates: [sale],
  };
  let linked = false;
  let sent = null;
  await page.route("**/api/v1/imports/pending-sales?*", (route) => route.fulfill({
    json: { account: 1, pending: [linked ? { ...item, remaining: "0", status: "registrada", links: [sale], candidates: [] } : item] },
  }));
  await page.route("**/api/v1/imports/difference-links", (route) => {
    sent = route.request().postDataJSON();
    linked = true;
    route.fulfill({ status: 201, json: { transaction: 77 } });
  });
  await page.route("**/api/v1/imports/difference-links/77", (route) => { linked = false; route.fulfill({ status: 204 }); });
  await page.setViewportSize({ width: 390, height: 844 });
  await login(page);
  await page.getByRole("button", { name: "Importar y exportar GBM" }).click();
  const section = page.getByRole("region", { name: "Cambios pendientes entre reportes" });
  await expect(section).toContainText("Pendiente de revisión");
  await expect(section.getByRole("button", { name: "Enlazar" })).toBeDisabled();
  await section.getByLabel("Operación que lo explica").selectOption("77");
  await section.getByRole("button", { name: "Enlazar" }).click();
  await expect(section).toContainText("Explicado por ti con");
  expect(sent).toMatchObject({ difference: "1:2:AAA", transaction: "77" });
  expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);
  await section.getByRole("button", { name: "Quitar el enlace de AAA" }).click();
  await expect(section).toContainText("Pendiente de revisión");
  expect(errors).toEqual([]);
});
