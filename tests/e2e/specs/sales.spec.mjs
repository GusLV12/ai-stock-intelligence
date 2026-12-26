import { expect, test } from "@playwright/test";
import { watchErrors } from "./helpers.mjs";

test("desglose por venta accesible y exportación del ejercicio", async ({ page }, testInfo) => {
  const errors = watchErrors(page);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/ventas");
  await page.getByLabel("Ejercicio (hora de México)").selectOption("2026");
  const aaa = page.getByRole("button", { name: /Ver detalle de AAA/ });
  await expect(aaa).toBeVisible();
  await page.getByLabel("Ejercicio (hora de México)").selectOption("2026"); // elegir el mismo no debe borrar los datos
  await expect(aaa).toBeVisible();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath("ventas-escritorio.png"), fullPage: true });
  await aaa.focus(); await page.keyboard.press("Enter");
  await expect(page.getByRole("dialog")).toContainText("AAA");
  await expect(page.getByRole("dialog")).toContainText("Comisión de venta");
  await page.screenshot({ path: testInfo.outputPath("ventas-detalle.png") });
  const search = page.getByRole("searchbox", { name: "Buscar emisora" });
  await search.pressSequentially("BBB");
  await expect(search).toHaveValue("BBB");
  await expect(search).toBeFocused();
  await page.getByRole("button", { name: /Abrir detalle de BBB/ }).click();
  await expect(page.getByRole("dialog")).toContainText("BBB");
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(page.getByRole("button", { name: /Abrir detalle de BBB/ })).toBeFocused();
  await page.getByRole("button", { name: /Ver detalle de BBB/ }).click();
  await expect(page.getByRole("dialog")).toContainText("BBB");
  await page.getByRole("button", { name: "Cerrar", exact: true }).click();
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Exportar resumen CSV" }).click();
  expect((await download).suggestedFilename()).toBe("ventas-2026.csv");
  const excel = page.waitForEvent("download");
  await page.getByRole("button", { name: "Exportar a Excel" }).click();
  expect((await excel).suggestedFilename()).toBe("ventas-2026.xlsx");
  const summary = page.waitForEvent("download");
  await page.getByRole("button", { name: "Descargar resumen" }).click();
  expect((await summary).suggestedFilename()).toBe("resumen-contador.xlsx");
  // En papel salen todas las ventas aunque la búsqueda filtre la pantalla, y no salen menú ni botones.
  await page.getByRole("searchbox", { name: "Buscar emisora" }).fill("no existe");
  await page.emulateMedia({ media: "print" });
  await expect(page.locator(".print-only")).toContainText("Ventas del ejercicio 2026");
  await expect(page.locator(".print-only tbody tr").first()).toBeVisible();
  await expect(page.locator(".sidebar")).toBeHidden();
  await expect(page.getByRole("button", { name: "Exportar a Excel" })).toBeHidden();
  await page.emulateMedia({ media: "screen" });
  expect(errors).toEqual([]);
});

test("importar CSV exige vista previa y confirmación", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/ventas");
  await page.getByLabel("Ejercicio (hora de México)").selectOption("2026");
  await page.getByRole("button", { name: "Importar movimientos" }).first().click();
  const csv = "operation,ticker,quantity,price,fees,currency,executed_at,broker_reference\nBUY,AAA,1,100,0,USD,2026-10-01T15:00:00Z,PRUEBA-1\nSELL,AAA,1,110,1,USD,2026-11-01T15:00:00Z,PRUEBA-2\n";
  await page.getByLabel("Archivo CSV").setInputFiles({ name: "movimientos.csv", mimeType: "text/csv", buffer: Buffer.from(csv) });
  await page.getByRole("button", { name: "Revisar archivo" }).click();
  await expect(page.getByRole("heading", { name: "Vista previa" })).toBeVisible();
  await expect(page.getByText("La revisión guarda el lote, pero todavía no crea movimientos.")).toBeVisible();
  await expect(page.getByText("Lista para importar")).toHaveCount(2);
  const preview = page.getByRole("region", { name: "Vista previa de importación" });
  await expect(preview).toContainText("2026-10-01T15:00:00");
  await page.getByRole("button", { name: "Cerrar", exact: true }).click();
  await page.getByRole("button", { name: "Importar movimientos" }).first().click();
  await page.getByLabel("Archivo CSV").setInputFiles({ name: "movimientos.csv", mimeType: "text/csv", buffer: Buffer.from(csv) });
  await page.getByRole("button", { name: "Revisar archivo" }).click();
  await expect(page.getByText("Lista para importar")).toHaveCount(2);
  await page.getByRole("button", { name: "Confirmar movimientos" }).click();
  await expect(page.getByRole("status").filter({ hasText: "Importación confirmada" })).toContainText("2 creados");
  await page.getByRole("button", { name: "Cerrar", exact: true }).click();
  await expect(page.getByRole("button", { name: /Ver detalle de AAA/ })).toHaveCount(2);
  await page.getByRole("button", { name: /Ver detalle de AAA/ }).first().click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.getByRole("dialog").getByRole("button", { name: "Cerrar" }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
});

test("selecciona la única cuenta aunque llegue después de abrir el formulario", async ({ page }) => {
  let releaseAccounts;
  const gate = new Promise((resolve) => { releaseAccounts = resolve; });
  await page.route("**/api/v1/accounts", async (route) => { await gate; await route.continue(); });
  await page.goto("/ventas");
  await page.getByRole("button", { name: "Importar movimientos" }).first().click();
  const account = page.getByRole("combobox", { name: "Cuenta", exact: true }).last();
  await expect(account).toHaveValue("");
  releaseAccounts();
  await expect(account).not.toHaveValue("");
  await expect(account.locator("option:checked")).toHaveText("Cuenta demo");
  await account.selectOption("");
  await expect(account).toHaveValue("");
});

test("la vista previa permanece vinculada a su cuenta y muestra los importes", async ({ page }) => {
  await page.route("**/api/v1/accounts", (route) => route.fulfill({ json: [{ id: 101, name: "Cuenta A" }, { id: 102, name: "Cuenta B" }] }));
  await page.route("**/api/v1/imports", (route) => route.fulfill({ status: 201, json: {
    id: 50, account: 101, status: "PREVIEW", rows: [{ row: 2, ticker: "AAA", status: "VALID", errors: [], data: { operation: "BUY", quantity: "1.25", price: "100", fees: "2", currency: "USD", executed_at: "2026-10-01T15:00:00+00:00" } }],
  } }));
  await page.goto("/ventas");
  const accounts = page.getByRole("combobox", { name: "Cuenta", exact: true });
  await accounts.first().selectOption("101");
  await page.getByRole("button", { name: "Importar movimientos" }).first().click();
  await page.getByLabel("Archivo CSV").setInputFiles({ name: "ficticio.csv", mimeType: "text/csv", buffer: Buffer.from("ficticio") });
  await page.getByRole("button", { name: "Revisar archivo" }).click();
  await expect(page.getByRole("heading", { name: "Vista previa" })).toBeVisible();
  await accounts.first().selectOption("102");
  await expect(accounts.last()).toHaveValue("101");
  await expect(page.getByRole("region", { name: "Vista previa de importación" })).toContainText("1.25");
  await expect(page.getByRole("region", { name: "Vista previa de importación" })).toContainText("100");
});

test("ofrece acciones cuando el ejercicio no tiene ventas", async ({ page }) => {
  await page.goto("/ventas");
  await page.getByLabel("Ejercicio (hora de México)").selectOption("2025");
  await expect(page.getByRole("heading", { name: "Sin ventas en 2025" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Ver portafolio" })).toBeVisible();
});

test("el costo promedio actualizado dice qué falta y muestra el resultado al traerlo", async ({ page }, testInfo) => {
  const errors = watchErrors(page);
  const row = { id: 1, account_id: 1, account: "GBM", ticker: "AAA", instrument: "AAA", asset_class: "ETF", executed_at: "2026-06-01T15:00:00Z", quantity: "1", estimated: true };
  const empty = { proceeds_mxn: null, cost_mxn: null, updated_cost_mxn: null, result_mxn: null };
  const full = { proceeds_mxn: "1870.00", cost_mxn: "2000.00", updated_cost_mxn: "2100.00", result_mxn: "-230.00" };
  const reply = (values, missing, reason) => ({
    year: 2026, note: "Referencia para tu contador: costo promedio.", reason: null, missing_fix: [], missing_inpc: missing, rows: [{ ...row, ...values, reason }],
    totals: { ...values, result_estimated: values.result_mxn, estimated_sales: 1, incomplete_sales: missing.length },
  });
  await page.route("**/api/v1/tax/years/2026/average-cost*", (route) => route.fulfill({
    json: route.request().method() === "POST" ? reply(full, [], null) : reply(empty, ["2026-05-01"], "falta algún INPC"),
  }));
  await page.goto("/ventas");
  await page.getByLabel("Ejercicio (hora de México)").selectOption("2026");
  const card = page.getByRole("region", { name: "Costo promedio actualizado" });
  await expect(card).toContainText("Ventas sin datos suficientes: 1");
  await card.getByRole("button", { name: "Traer INPC y tipos de cambio" }).click();
  await expect(card).toContainText("2,100.00");
  await expect(card.getByRole("button", { name: "Traer INPC y tipos de cambio" })).toHaveCount(0);
  await card.getByText("Ver cada venta (1)").click();
  await expect(card.getByRole("cell", { name: /usa datos estimados; fondo: confirmar/ })).toBeVisible();
  await card.screenshot({ path: testInfo.outputPath("promedio.png") });
  await page.setViewportSize({ width: 375, height: 800 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  expect(errors).toEqual([]);
});

test("el balance de las ventas dice aciertos, promedios y lo que valdrían hoy", async ({ page }) => {
  const errors = watchErrors(page);
  const side = (count, average, average_pct, average_days) => ({ count, total: "0.00", average, average_pct, average_days, days_from: count });
  const row = (ticker, over) => ({ ticker, date: "2026-04-22", quantity: "10", net: "12345.67", result: "2345.67", result_pct: "23.46", days: 120, today: "11111.11", after: "-1234.56", estimated: false, ...over });
  const summary = { count: 3, result: "2300.00", won_pct: "66.67", won: side(2, "1200.00", "20.00", 120), lost: side(1, "-100.00", "-5.00", 1), estimated: 1, after: { count: 2, rose: 0, fell: 2, difference: "-1234.56", missing: ["CCC"], date: "2026-12-18" } };
  await page.route("**/api/v1/portfolio/sales-review", (route) => route.fulfill({ json: { by_currency: { USD: { summary, rows: [row("AAA"), row("BBB", { result: "-100.00", result_pct: "-5.00" }), row("CCC", { today: null, after: null, days: null, estimated: true })] } } } }));
  await page.goto("/ventas");
  const card = page.getByRole("region", { name: "Cómo te ha ido al vender" });
  await expect(card.getByText("2 de 3", { exact: true })).toBeVisible();
  await expect(card.getByText(/20\.00\s?% por venta; 120 días con los títulos/)).toBeVisible();
  await expect(card.getByText(/0 subieron y 2 bajaron\. Hoy esos títulos valdrían \$1,234\.56 USD menos de lo que recibiste, contando 2 de 3 ventas\./)).toBeVisible();
  await expect(card.getByText(/Sin cierres para comparar con hoy: CCC/)).toBeVisible();
  await card.getByText("Ver cada venta (3)").click();
  await expect(card.getByRole("row", { name: /CCC/ })).toContainText("Estimada");
  for (const width of [320, 390, 1280]) {
    await page.setViewportSize({ width, height: 900 });
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
    expect(await card.locator(".tablewrap").evaluate((el) => el.scrollWidth - el.clientWidth), `tabla a ${width} px`).toBeLessThanOrEqual(0);
    if (process.env.VER) await card.screenshot({ path: `${process.env.VER}/vender${width}.png` });
  }
  expect(errors).toEqual([]);
});

test("el balance de las ventas se calcula con el libro y no depende del ejercicio", async ({ page }) => {
  await page.goto("/ventas");
  const card = page.getByRole("region", { name: "Cómo te ha ido al vender" });
  await card.getByText(/^Ver cada venta/).click();
  await expect(card.getByRole("row", { name: /AAA/ }).first()).toBeVisible();
  await page.getByLabel("Ejercicio (hora de México)").selectOption("2025");
  await expect(page.getByRole("heading", { name: "Sin ventas en 2025" })).toBeVisible();
  await expect(card.getByRole("row", { name: /AAA/ }).first()).toBeVisible();
});

test("antes de cerrar el año: lo ganado, las pérdidas sin vender y lo que falta", async ({ page }) => {
  const errors = watchErrors(page);
  const row = (ticker, result, over) => ({ ticker, fund: false, value_mxn: "12345.67", updated_cost_mxn: "12345.67", result_mxn: result, estimated: false, price_at: "2026-12-24T21:00:00Z", reason: null, ...over });
  const sold = { shares: 12, shares_mxn: "10000.00", funds: 3, funds_mxn: "2000.00", estimated: 0 };
  const base = { year: 2026, today: "2026-12-25", sold, fx: { rate: "19.8440", provider: "YAHOO_UNOFFICIAL", observed_at: "2026-12-25T13:00:00Z" }, price_at: "2026-12-24T21:00:00Z", missing_fix: [] };
  const missing = { ...base, rows: [row("AAA", "-12345.67"), row("BBB", null, { value_mxn: null, updated_cost_mxn: null, reason: "falta algún INPC" })], losing: { count: null, losses_mxn: null, after_mxn: null, estimated: ["AAA"] }, missing_inpc: ["2026-05-01"] };
  const full = { ...base, reason: null, rows: [row("AAA", "-12345.67", { estimated: true }), row("BBB", "500.00"), row("ORO", "300.00", { fund: true })], losing: { count: 1, losses_mxn: "-12345.67", after_mxn: "-2345.67", estimated: ["AAA"] }, missing_inpc: [] };
  await page.route("**/api/v1/tax/year-end", (route) => route.fulfill({ json: route.request().method() === "POST" ? full : missing }));
  await page.goto("/ventas");
  const card = page.getByRole("region", { name: "Antes de cerrar 2026" });
  await expect(card.getByText("Falta un dato de alguna acción")).toBeVisible();
  await expect(card.getByText(/Sin datos suficientes: BBB/)).toBeVisible();
  await card.getByRole("button", { name: "Traer INPC y tipos de cambio" }).click();
  await expect(card.getByText(/en 12 ventas de acciones; aparte, \+\$2,000\.00 en 3 ventas de fondos/)).toBeVisible();
  await expect(card.getByText(/en 1 acción que hoy vale menos que su costo/)).toBeVisible();
  await expect(card.getByText(/la pérdida que sobra puede restarse en los diez años siguientes/)).toBeVisible();
  await expect(card.getByText(/AAA: el costo incluye compras estimadas/)).toBeVisible();
  await card.getByText("Ver cada posición (3)").click();
  await expect(card.getByRole("row", { name: /ORO/ })).toContainText("Fondo, aparte");
  for (const width of [320, 390, 1280]) {
    await page.setViewportSize({ width, height: 900 });
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
    expect(await card.locator(".tablewrap").evaluate((el) => el.scrollWidth - el.clientWidth), `tabla a ${width} px`).toBeLessThanOrEqual(0);
    if (process.env.VER) await card.screenshot({ path: `${process.env.VER}/cierre${width}.png` });
  }
  expect(errors).toEqual([]);
});

test("el 10 % de los dividendos: por mes, fecha límite y lo que falta", async ({ page }) => {
  const errors = watchErrors(page);
  const row = (month, year, due, tax, tickers = ["AAA"]) => ({ month, year, due, tickers, net_mxn: tax && String(Number(tax) * 10), tax_mxn: tax });
  const old = row("2025-12-01", 2025, "2026-01-17", "16.20");
  const last = row("2026-12-01", 2026, "2027-01-17", "1234.50", ["AAA", "BBB", "CCC", "DDD", "EEE", "FND"]);
  const base = { year: 2026, before_mxn: "16.20", funds: ["FND"] };
  const missing = { ...base, rows: [old, { ...last, net_mxn: null, tax_mxn: null }], current_mxn: null, total_mxn: null, next: { ...last, tax_mxn: null }, missing_fix: ["2026-12-08"] };
  const full = { ...base, reason: null, rows: [old, last], current_mxn: "1234.50", total_mxn: "1250.70", next: last, missing_fix: [] };
  await page.route("**/api/v1/tax/dividends", (route) => route.fulfill({ json: route.request().method() === "POST" ? full : missing }));
  await page.goto("/ventas");
  const card = page.getByRole("region", { name: "El 10 % de tus dividendos" });
  await expect(card.getByText("No evaluable", { exact: true })).toBeVisible();
  await card.getByRole("button", { name: "Traer tipos de cambio" }).click();
  await expect(card.getByText("$1,234.50 MXN por diciembre de 2026")).toBeVisible();
  await expect(card.getByText(/repartieron fondos \(FND\)/)).toBeVisible();
  await expect(card.getByRole("button", { name: "Traer tipos de cambio" })).toHaveCount(0);
  await card.getByText("Ver cada mes (2)").click();
  await expect(card.getByRole("row").nth(1)).toContainText("diciembre de 2026");
  for (const width of [320, 390, 1280]) {
    await page.setViewportSize({ width, height: 900 });
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
    expect(await card.locator(".tablewrap").evaluate((el) => el.scrollWidth - el.clientWidth), `tabla a ${width} px`).toBeLessThanOrEqual(0);
    if (process.env.VER) await card.screenshot({ path: `${process.env.VER}/diez${width}.png` });
  }
  expect(errors).toEqual([]);
});
