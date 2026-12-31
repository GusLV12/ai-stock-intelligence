import { readFile } from "node:fs/promises";
import { expect, test } from "@playwright/test";
import os from "node:os";
import path from "node:path";
import { login, openTab, watchErrors } from "./helpers.mjs";

// La pantalla vuelve a pedir datos sola: una petición simulada que siga en curso al terminar no es un fallo.
test.afterEach(({ page }) => page.unrouteAll({ behavior: "ignoreErrors" }));

test("el portafolio muestra las posiciones ficticias sin errores", async ({ page }, testInfo) => {
  const errors = watchErrors(page);
  await login(page);
  for (const t of ["AAA", "BBB", "CCC", "DDD"]) {
    await expect(page.getByRole("rowheader", { name: t, exact: true })).toBeVisible();
  }
  const summary = page.getByRole("region", { name: "Resumen" });
  await expect(summary).toContainText("Valor total con efectivo");
  await expect(summary.getByRole("heading", { name: "Detalle en USD" })).toBeVisible();
  await expect(summary).toContainText("Ganancia no realizada");
  // La moneda se declara una vez y cada fila lleva el $, sin repetir USD.
  await expect(page.getByRole("region", { name: "Posiciones" })).toContainText("importes en USD");
  await expect(page.getByRole("row", { name: /AAA/ })).toContainText("$112.40");
  await expect(page.getByRole("button", { name: "Menú", exact: true })).toBeHidden(); // solo existe en el teléfono
  await page.screenshot({ path: testInfo.outputPath("portafolio-escritorio.png"), fullPage: true });
  expect(errors).toEqual([]);
});

test("la conversión de referencia identifica pesos mexicanos", async ({ page }) => {
  await page.route(/\/api\/v1\/portfolio\/dashboard(?:\?.*)?$/, async (route) => {
    const response = await route.fetch();
    const data = await response.json();
    data.fx = { pair: "USD/MXN", rate: "18.5", provider: "DEMO", observed_at: "2026-11-13T18:00:00Z", total_value_mxn: "5000.00", is_fallback: false };
    await route.fulfill({ response, json: data });
  });
  await login(page);
  const summary = page.getByRole("region", { name: "Resumen" });
  await expect(summary).toContainText("5,000.00 MXN");
  await expect(summary).toContainText("USD/MXN 18.5");
});

test("los cambios entre reportes van plegados y sin ceros de relleno", async ({ page }) => {
  await page.route(/\/api\/v1\/portfolio\/dashboard\?source=report$/, async (route) => {
    const response = await route.fetch();
    const data = await response.json();
    data.report = {
      as_of: "2026-11-28T18:00:00Z", previous_as_of: "2026-11-13T18:00:00Z",
      changes: [
        { ticker: "AAA", previous: "4.500000000000000000", current: "3.500000000000000000", kind: "disminucion" },
        { ticker: "EEE", previous: "0", current: "1200.120450000000000000", kind: "aumento" },
      ],
    };
    await route.fulfill({ response, json: data });
  });
  await login(page);
  const detail = page.getByText("4.5 → 3.5", { exact: true });
  await expect(detail).toBeHidden();
  await page.getByText("2 cambios de cantidad frente a").click();
  await expect(detail).toBeVisible();
  await expect(page.getByText("0 → 1,200.12045", { exact: true })).toBeVisible();
  await expect(page.getByText("nueva", { exact: true })).toBeVisible();
});

test("sin efectivo no se presenta un total", async ({ page }) => {
  await page.route(/\/api\/v1\/portfolio\/dashboard\?source=report$/, async (route) => {
    const response = await route.fetch();
    const data = await response.json();
    Object.assign(data.totals_by_currency.USD, { cash: null, total_value: null, cash_observed_at: null, cash_complete: false });
    data.fx = null;
    await route.fulfill({ response, json: data });
  });
  await login(page);
  const summary = page.getByRole("region", { name: "Resumen" });
  await expect(summary.getByRole("heading", { name: "Valor de las posiciones" })).toBeVisible();
  await expect(summary).toContainText("No se suma un total: no hay efectivo reportado.");
});

test("si las fuentes discrepan sobre el efectivo no se presenta un total", async ({ page }) => {
  await page.route(/\/api\/v1\/portfolio\/dashboard\?source=report$/, async (route) => {
    const response = await route.fetch();
    const data = await response.json();
    Object.assign(data.totals_by_currency.USD, { cash: null, total_value: null, cash_observed_at: null, cash_complete: false });
    data.report = { ...(data.report ?? {}), as_of: "2026-11-28T18:00:00Z", cash_conflict: true };
    data.fx = null;
    await route.fulfill({ response, json: data });
  });
  await login(page);
  const summary = page.getByRole("region", { name: "Resumen" });
  await expect(summary.getByRole("heading", { name: "Valor de las posiciones" })).toBeVisible();
  await expect(summary).toContainText("los archivos difieren sobre el efectivo");
});

test("solo dólares y pesos llevan $, y un residuo no sale como −$0.00", async ({ page }) => {
  await page.route(/\/api\/v1\/portfolio\/dashboard\?source=report$/, async (route) => {
    const response = await route.fetch();
    const data = await response.json();
    const row = { ...data.positions[0], ticker: "AAA", average_cost: "10", market_price: "11", market_value: "1234.5", unrealized_pnl: "-0.001", unrealized_pct: "-0.001" };
    data.positions = [{ ...row, currency: "USD" }, { ...row, currency: "EUR" }];
    data.totals_by_currency.EUR = data.totals_by_currency.USD;
    await route.fulfill({ response, json: data });
  });
  await login(page);
  const row = page.getByRole("table", { name: "Posiciones" }).getByRole("row", { name: /AAA/ });
  await expect(row).toContainText("$1,234.50");
  await expect(row).toContainText("$0.00");
  await expect(row).not.toContainText("−");
  await page.getByLabel("Moneda del resumen").selectOption("EUR");
  await expect(row).toContainText("1,234.50");
  await expect(row).not.toContainText("$");
});

test("la tabla de posiciones se ordena por columna", async ({ page }) => {
  await login(page);
  const table = page.getByRole("table", { name: "Posiciones" });
  const tickers = () => table.getByRole("rowheader").allTextContents();
  const header = table.getByRole("columnheader", { name: "Emisora" });
  await header.getByRole("button").click();
  await expect(header).toHaveAttribute("aria-sort", "ascending");
  expect(await tickers()).toEqual(["AAA", "BBB", "CCC", "DDD"]);
  await header.getByRole("button").click();
  await expect(header).toHaveAttribute("aria-sort", "descending");
  expect(await tickers()).toEqual(["DDD", "CCC", "BBB", "AAA"]);
});

test("las tablas se descargan en CSV con el orden que se ve en pantalla", async ({ page }) => {
  await login(page);
  const table = page.getByRole("table", { name: "Posiciones" });
  await table.getByRole("columnheader", { name: "Emisora" }).getByRole("button").click();
  const download = page.waitForEvent("download");
  await page.getByRole("region", { name: "Posiciones" }).getByRole("button", { name: "Descargar CSV" }).click();
  const file = await download;
  expect(file.suggestedFilename()).toBe("posiciones.csv");
  const lines = (await readFile(await file.path(), "utf8")).trim().split("\r\n");
  expect(lines[0]).toContain('"Emisora","Títulos","Costo promedio"');
  expect(lines.slice(1).map((l) => l.split(",")[0])).toEqual(['"AAA"', '"BBB"', '"CCC"', '"DDD"']);
});

test("las columnas de Posiciones se eligen, se recuerdan y se descargan", async ({ page }) => {
  const errors = watchErrors(page);
  await page.route("**/api/v1/portfolio/price-range", (route) => route.fulfill({ json: { rows: [
    { ticker: "AAA", currency: "USD", price: "110", sector: "Semiconductores", reason: null, high: "200", low: "90", from_high_pct: "-45.00", place_pct: "18.18", date: "2026-12-24", since: "2025-12-24", complete: true, provider: "YAHOO_UNOFFICIAL", average_cost: "120", break_even: "120.30", to_break_even_pct: "9.36", fee_pct: "0.25", fee_year: 2026 },
  ] } }));
  await login(page);
  const region = page.getByRole("region", { name: "Posiciones" });
  const heads = () => region.getByRole("columnheader").allTextContents();
  await expect(region.getByRole("rowheader").first()).toBeVisible();
  const usual = await heads();
  expect(usual).toHaveLength(9);
  await region.getByText("Columnas", { exact: true }).click();
  await expect(region.getByRole("checkbox", { name: "Valor" })).toHaveCount(0); // lo principal no se quita
  await expect(region.getByRole("button", { name: "Volver a las de siempre" })).toHaveCount(0);
  for (const name of ["Sector", "Costo total", "Desde su máximo", "Recuperas tu costo en"]) await region.getByRole("checkbox", { name }).check();
  await region.getByRole("checkbox", { name: "Peso" }).uncheck();
  const row = region.getByRole("row", { name: /AAA/ });
  await expect(row).toContainText("Semiconductores");
  await expect(row).toContainText("$120.30tiene que subir 9.36%");
  await page.keyboard.press("Escape");
  await region.getByRole("columnheader", { name: "Sector" }).getByRole("button").click();
  await expect(region.getByRole("rowheader").first()).toContainText("AAA"); // las que no tienen sector van al final
  if (process.env.VER) await region.screenshot({ path: `${process.env.VER}/columnas1280.png` });

  await page.reload();
  await expect(region.getByRole("columnheader", { name: "Sector" })).toBeVisible();
  const chosen = await heads();
  expect(chosen).not.toContain("Peso");
  const download = page.waitForEvent("download");
  await region.getByRole("button", { name: "Descargar CSV" }).click();
  const lines = (await readFile(await (await download).path(), "utf8")).replace("\ufeff", "").trim().split("\r\n").map((l) => l.slice(1, -1).split('","'));
  expect(lines[0].slice(0, -2)).toEqual(chosen);
  const aaa = lines.find((l) => l[0] === "AAA");
  expect([aaa[lines[0].indexOf("Sector")], aaa[lines[0].indexOf("Recuperas tu costo en")]]).toEqual(["Semiconductores", "120.30"]);

  await region.getByText("Columnas", { exact: true }).click();
  for (const width of [320, 390]) {
    await page.setViewportSize({ width, height: 900 });
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
    expect(await region.locator(".tablewrap").evaluate((el) => el.scrollWidth - el.clientWidth), `tabla a ${width} px`).toBeLessThanOrEqual(0);
    if (process.env.VER) await region.screenshot({ path: `${process.env.VER}/columnas${width}.png` });
  }
  await page.setViewportSize({ width: 1280, height: 900 });
  await region.getByRole("button", { name: "Volver a las de siempre" }).click();
  expect(await heads()).toEqual(usual);
  expect(errors).toEqual([]);
});

test("el tema elegido se conserva al recargar y no depende del sistema", async ({ page }) => {
  const errors = watchErrors(page);
  await page.emulateMedia({ colorScheme: "light" });
  await login(page);
  const background = () => page.evaluate(() => getComputedStyle(document.body).backgroundColor);
  const light = await background();
  await page.getByRole("button", { name: "Tema: automático" }).click();
  await page.getByRole("button", { name: "Tema: claro" }).click();
  await expect(page.getByRole("button", { name: "Tema: oscuro" })).toBeVisible();
  const dark = await background();
  expect(dark).not.toBe(light);
  await page.reload();
  await expect(page.getByRole("button", { name: "Tema: oscuro" })).toBeVisible();
  expect(await background()).toBe(dark);
  await page.getByRole("button", { name: "Tema: oscuro" }).click();
  await expect.poll(background).toBe(light);
  expect(errors).toEqual([]);
});

test("conciliación GBM accesible en móvil con movimiento reducido", async ({ page }) => {
  const errors = watchErrors(page);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.emulateMedia({ reducedMotion: "reduce" });
  await login(page);
  // En móvil la tabla cabe sin desplazarse de lado.
  const wrap = page.getByRole("region", { name: "Posiciones" }).locator(".tablewrap");
  expect(await wrap.evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(0);
  await page.getByRole("button", { name: "Importar y exportar GBM" }).focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { name: "Actualizar con GBM" })).toBeVisible();
  await expect(page.getByLabel("Cuenta GBM")).toHaveValue(/.+/);
  await page.getByLabel("Archivo XLSX").setInputFiles({ name: "invalido.xlsx", mimeType: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", buffer: Buffer.from("archivo no válido") });
  await page.getByRole("button", { name: "Cargar y comparar" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "No se pudo leer el XLSX" })).toBeVisible();
  await page.getByLabel("Archivo XLSX").setInputFiles(path.join(os.tmpdir(), "asi-e2e-gbm_1794613125783.xlsx"));
  await page.getByRole("button", { name: "Cargar y comparar" }).click();
  await expect(page.getByRole("heading", { name: "Resultado de la conciliación" })).toBeVisible();
  await expect(page.getByText("La carga no crea movimientos en el libro.")).toBeVisible();
  // El panel propone el ajuste, pero nada se aplica sin confirmarlo.
  const panel = page.getByRole("region", { name: "Ajustar el libro al reporte" });
  await expect(panel.getByRole("button", { name: /Aplicar \d+ movimiento/ })).toBeDisabled();
  await expect(panel.getByRole("checkbox")).not.toBeChecked();
  await page.getByRole("button", { name: "Posiciones", exact: true }).click();
  await expect(page.getByRole("table", { name: "Posiciones" }).getByRole("rowheader", { name: "AAA", exact: true })).toBeVisible();
  expect(errors.filter((e) => !e.includes("400"))).toEqual([]);
});

test("todas las pantallas cargan con sesión y sin errores de JavaScript", async ({ page }) => {
  const errors = watchErrors(page);
  await login(page);
  for (const path of ["/tecnico", "/quant", "/paper", "/inteligencia", "/screener", "/fair-value", "/calculadoras", "/asistente", "/ventas", "/movimientos"]) {
    const res = await page.goto(path);
    expect(res.status(), path).toBeLessThan(400);
    await expect(page.getByRole("heading", { level: 1 }).first(), path).toBeVisible();
    await expect(page.getByLabel("Usuario"), `${path} no debe pedir login`).toHaveCount(0);
  }
  expect(errors).toEqual([]);
});

test("la evolución compara tus acciones con el mismo dinero en el S&P 500", async ({ page }) => {
  const errors = watchErrors(page);
  const points = (values) => values.map((value, i) => ({ date: `2026-06-0${i + 1}`, value, invested: "1000.00" }));
  const documented = {
    from: "2026-06-01", to: "2026-06-03", points: points(["1000.00", "1050.00", "1100.00"]), start_value: "1000.00", end_value: "1100.00",
    bought: "0.00", sold: "0.00", income: "0.00", gain: "100.00", twr_pct: "10.00", money_pct: null, split_adjusted: "", annualized: false, reason: null,
    benchmark: { ticker: "VOO", points: points(["1000.00", "1010.00", "1040.00"]), end_value: "1040.00", gain: "40.00", twr_pct: "4.00", difference: "60.00", money_pct: null, reason: null },
  };
  await page.route("**/api/v1/portfolio/history", (route) => route.fulfill({ json: { available: true, currency: "USD", documented, reports: [] } }));
  await login(page);
  await openTab(page, "Rendimiento");
  const card = page.getByRole("region", { name: "Evolución de tus acciones" });
  await expect(card.getByText("Mismo dinero en VOO (S&P 500)")).toBeVisible();
  await expect(card.getByText("tus acciones: $60.00 más")).toBeVisible();
  await expect(card.getByText(/su TWR es .*4\.00/)).toBeVisible();
  // Leyenda con el último valor de cada línea o el del día señalado; sin el logo de la librería.
  await expect(card.getByRole("listitem").filter({ hasText: "Tus acciones" })).toContainText("$1,100.00");
  await expect(card.getByText(/^Al 3 jun 2026\. Señala un punto/)).toBeVisible();
  await expect(card.locator('a[href*="tradingview"]')).toHaveCount(0);
  await card.locator(".chartbox").hover({ position: { x: 4, y: 100 } });
  await expect(card.getByRole("listitem").filter({ hasText: "Tus acciones" })).toContainText("$1,000.00");
  await page.mouse.move(0, 0);
  for (const width of [390, 1280]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
    await card.scrollIntoViewIfNeeded();
    if (process.env.VER) await card.screenshot({ path: `${process.env.VER}/evo${width}.png` });
  }
  await expect(card.getByText(/de tus PDF/)).toHaveCount(0);
  documented.benchmark = { reason: "Sin comparación con el S&P 500: faltan cierres de VOO en el periodo." };
  documented.from_pdf = { count: 14, tickers: "AAA, BBB" };
  documented.not_counted = { count: 1, tickers: "CCC" };
  await page.reload();
  await expect(card.getByText(/faltan cierres de VOO/)).toBeVisible();
  await expect(card.getByText(/Incluye 14 operaciones de AAA, BBB de tus PDF que todavía no están en tu libro/)).toBeVisible();
  await expect(card.getByText(/no cuentan 1 operación de CCC de tus PDF que no está en tu libro/)).toBeVisible();
  expect(errors).toEqual([]);
});

test("la evolución en pesos trae el INPC que falta y separa tipo de cambio e inflación", async ({ page }) => {
  const errors = watchErrors(page);
  const mxn = { gain: "160.00", fx_effect: "-200.00", money_pct: "8.40", real_gain: null, real_money_pct: null, inflation_pct: null, missing_fix: [], missing_inpc: ["2026-05-01"] };
  const documented = {
    from: "2025-05-01", to: "2026-06-03", points: [{ date: "2025-05-01", value: "100.00", invested: "100.00" }, { date: "2026-06-03", value: "120.00", invested: "100.00" }],
    start_value: "100.00", end_value: "120.00", bought: "0.00", sold: "0.00", income: "0.00", gain: "20.00", twr_pct: "20.00", money_pct: "18.00", split_adjusted: "", annualized: true, reason: null,
    benchmark: { reason: "Sin comparación." }, mxn,
  };
  const body = { available: true, currency: "USD", documented, reports: [] };
  await page.route("**/api/v1/portfolio/history", (route) => {
    if (route.request().method() === "GET") return route.fulfill({ json: body });
    const filled = { ...mxn, missing_inpc: [], real_gain: "-40.00", real_money_pct: "-1.50", inflation_pct: "10.00" };
    return route.fulfill({ json: { ...body, documented: { ...documented, mxn: filled }, fetch_reason: null } });
  });
  await login(page);
  await openTab(page, "Rendimiento");
  const card = page.getByRole("region", { name: "Evolución de tus acciones" });
  await expect(card.getByText("+$160.00")).toBeVisible();
  await expect(card.getByText("−$200.00")).toBeVisible();
  await expect(card.getByText(/Falta el INPC de mayo de 2026/)).toBeVisible();
  await expect(card.getByText("Después de la inflación")).toHaveCount(0); // sin el dato no se enseña una cifra
  await card.getByRole("button", { name: "Traer de Banxico" }).click();
  await expect(card.getByText("−$40.00")).toBeVisible();
  await expect(card.getByText(/inflación de México en el periodo fue de 10\.00%/)).toBeVisible();
  await expect(card.getByRole("button", { name: "Traer de Banxico" })).toHaveCount(0);
  for (const width of [390, 1280]) {
    await page.setViewportSize({ width, height: 900 });
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
    if (process.env.VER) await card.screenshot({ path: `${process.env.VER}/pes${width}.png` });
  }
  expect(errors).toEqual([]);
});

test("la ganancia por acción suma ventas, posición y dividendos, también de lo vendido", async ({ page }) => {
  const errors = watchErrors(page);
  const row = (ticker, held, realized, unrealized, dividends, total, pct, estimated = false) => ({
    ticker, held, realized, unrealized, dividends, total, total_pct: pct, estimated, bought: "1000.00", currency: "USD", price_at: held ? "2026-12-24T21:00:00Z" : null,
  });
  const usd = {
    totals: { realized: "57.60", unrealized: "-60.60", dividends: "4.50", total: "1.50", bought: "2000.00", total_pct: "0.08" },
    rows: [row("XYZ", true, "77.60", "-60.60", "4.50", "21.50", "2.15", true), row("OLD", false, "-20.00", "0.00", "0.00", "-20.00", "-2.00")],
    unpriced: [], price_at: "2026-12-24T21:00:00Z",
  };
  await page.route("**/api/v1/portfolio/results", (route) => route.fulfill({ json: { by_currency: { USD: usd } } }));
  await login(page);
  await openTab(page, "Rendimiento");
  const card = page.getByRole("region", { name: "Cuánto has ganado con cada acción" });
  await expect(card.getByText("+0.08% de todo lo que compraste")).toBeVisible();
  await expect(card.getByText(/La mejor: XYZ \(\+\$21\.50\)\. La peor: OLD \(−\$20\.00\)/)).toBeVisible();
  await card.getByText("Ver cada emisora (2; tienes 1)").click();
  await expect(card.getByRole("row", { name: /OLD/ })).toContainText("Vendida");
  await expect(card.getByRole("rowheader")).toHaveText([/^XYZ/, /^OLD/]);
  await expect(card.getByRole("columnheader", { name: "Total", exact: true })).toHaveAttribute("aria-sort", "descending");
  await card.getByRole("button", { name: "Sin vender" }).click(); // lo vendido no tiene esa cifra: va al final en los dos sentidos
  await expect(card.getByRole("rowheader")).toHaveText([/^XYZ/, /^OLD/]);
  await card.getByRole("button", { name: "Sin vender" }).click();
  await expect(card.getByRole("rowheader")).toHaveText([/^XYZ/, /^OLD/]);
  await card.getByRole("button", { name: "Total", exact: true }).click();
  await card.getByRole("button", { name: "Total", exact: true }).click();
  await expect(card.getByRole("rowheader")).toHaveText([/^OLD/, /^XYZ/]);
  const csv = page.waitForEvent("download");
  await card.getByRole("button", { name: "Descargar CSV" }).click();
  const rows = (await readFile(await (await csv).path(), "utf8")).trim().split("\r\n");
  expect(rows[1]).toMatch(/^"OLD",.*"USD","No"/);
  expect(rows[2]).toMatch(/^"XYZ",.*"USD","Sí","Sí"$/);
  await expect(card.getByRole("row", { name: /XYZ/ })).toContainText("+$77.60");
  await expect(card.getByText(/Con compras o ventas estimadas: XYZ/)).toBeVisible();
  for (const width of [320, 390, 1280]) {
    await page.setViewportSize({ width, height: 900 });
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
    expect(await card.locator(".tablewrap").evaluate((e) => e.scrollWidth - e.clientWidth), `tabla a ${width} px`).toBeLessThanOrEqual(0);
    if (process.env.VER) await card.screenshot({ path: `${process.env.VER}/gan${width}.png` });
  }
  usd.unpriced = ["XYZ"];
  usd.rows = [usd.rows[1], { ...usd.rows[0], unrealized: null, total: null, total_pct: null }];
  usd.totals = { ...usd.totals, unrealized: null, total: null, total_pct: null };
  await page.reload();
  await expect(card.getByText("falta algún precio")).toBeVisible();
  await expect(card.getByText(/Sin precio guardado: XYZ/)).toBeVisible();
  expect(errors).toEqual([]);
});

test("el resumen dice cuánto has metido y cuánto llevas ganado en total", async ({ page }) => {
  const errors = watchErrors(page);
  const money = {
    deposits: "1000.00", withdrawals: "200.00", recorded: "800.00", unrecorded: "50.00", invested: "850.00", recorded_mxn: "14000.00",
    from: "2026-01-05T18:00:00Z", to: "2026-11-25T18:00:00Z", reason: null, gain_pct: "10.00",
  };
  const usd = { totals: { realized: "150.00", unrealized: "-70.00", dividends: "5.00", total: "85.00", bought: "2000.00", total_pct: "4.25" }, rows: [], unpriced: [], price_at: null, money };
  await page.route("**/api/v1/portfolio/results", (route) => route.fulfill({ json: { by_currency: { USD: usd } } }));
  await login(page);
  const summary = page.getByRole("region", { name: "Resumen" });
  await expect(summary).toContainText("≈ $850.00 USD");
  await expect(summary).toContainText("incluye $50.00 estimados: tus compras superan los depósitos registrados, que llegan al 25 nov 2026.");
  await expect(summary).toContainText("Lo registrado son $14,000.00 MXN al FIX de cada día.");
  await expect(summary).toContainText("+$85.00 USD");
  await expect(summary).toContainText("+10.00% de lo que has metido");
  await expect(summary).toContainText("solo lo que no has vendido");
  await expect(summary).toContainText("+$150.00Según tu libro; el reporte no la incluye.");
  for (const width of [320, 390, 1280]) {
    await page.setViewportSize({ width, height: 900 });
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
    if (process.env.VER) await summary.screenshot({ path: `${process.env.VER}/din${width}.png` });
  }
  usd.money = { ...money, unrecorded: "0.00", invested: "800.00", recorded_mxn: null };
  await page.reload();
  await expect(summary).toContainText("$800.00 USD");
  await expect(summary).not.toContainText("≈");
  await expect(summary).not.toContainText("MXN al FIX");
  usd.money = { ...money, unrecorded: null, invested: null, gain_pct: null, reason: "El libro no tiene los depósitos de esta inversión." };
  usd.totals = { ...usd.totals, unrealized: null, total: null, total_pct: null };
  await page.reload();
  await expect(summary).toContainText("No evaluable");
  await expect(summary).toContainText("El libro no tiene los depósitos de esta inversión.");
  await expect(summary).toContainText("Falta algún precio.");
  expect(errors).toEqual([]);
});

test("si falta registrar un split se dice y no se inventa una pérdida", async ({ page }) => {
  const row = { ticker: "AAA", held: true, estimated: false, bought: "1000.00", realized: "0.00", unrealized: null, dividends: "0.00", total: null, total_pct: null, index: null, versus: null };
  const usd = { totals: { ...row, unrealized: null }, rows: [row], unpriced: [], splits: [{ ticker: "AAA", reason: "hubo un split el 06/07/2026 que falta registrar en tu libro" }], price_at: null };
  await page.route("**/api/v1/portfolio/results", (route) => route.fulfill({ json: { by_currency: { USD: usd } } }));
  await login(page);
  await openTab(page, "Rendimiento");
  const card = page.getByRole("region", { name: "Cuánto has ganado con cada acción" });
  await expect(card).toContainText("AAA: hubo un split el 06/07/2026 que falta registrar en tu libro. Por eso no hay total.");
  await expect(card).toContainText("falta aclarar un split");
  await expect(card).not.toContainText("Sin precio guardado");
  await page.setViewportSize({ width: 320, height: 800 });
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
});

test("la ganancia por acción se actualiza cuando cambian los precios", async ({ page }) => {
  let prices = false;
  let fail = false;
  const usd = () => ({ totals: { realized: "0.00", unrealized: "1.00", dividends: "0.00", total: prices ? "7.00" : "1.00", bought: "100.00", total_pct: "1.00" }, rows: [], unpriced: [], price_at: null });
  await page.route("**/api/v1/portfolio/results", (route) => (fail ? route.fulfill({ status: 500, json: {} }) : route.fulfill({ json: { by_currency: { USD: usd() } } })));
  await page.route("**/api/v1/market/fx/refresh", (route) => route.fulfill({ json: { updated: false } }));
  await page.route("**/api/v1/market/prices/refresh", async (route) => {
    await expect(card.getByText("+$1.00").first()).toBeVisible(); // primero se ve la cifra anterior
    prices = true;
    await route.fulfill({ json: { updated: 1 } });
  });
  const card = page.getByRole("region", { name: "Cuánto has ganado con cada acción" });
  await login(page);
  await openTab(page, "Rendimiento");
  await expect(card.getByText("+$7.00")).toBeVisible();
  fail = true; // un fallo posterior conserva lo que ya se veía
  await openTab(page, "Posiciones");
  await page.getByRole("button", { name: "Libro contable" }).click();
  await openTab(page, "Rendimiento");
  await expect(card.getByText("+$7.00")).toBeVisible();
});

test("los dividendos de 12 meses se comparan con el costo y dicen lo que no se puede evaluar", async ({ page }) => {
  const errors = watchErrors(page);
  const payer = { ticker: "XYZ", per_share: "2.500", payments: 4, last_ex: "2026-06-01", income: "25.00", yield_on_cost_pct: "5.00", yield_pct: "2.50" };
  const data = {
    currency: "USD", as_of: "2026-06-30", income: "25.00", yield_on_cost_pct: "2.50", yield_pct: "1.67", payers: [payer], without_dividends: ["ABC"], not_evaluable: [],
    calendar: [{ month: "2027-03", income: "12.50", payments: [{ ticker: "XYZ", around: "2027-03-01", income: "7.50" }, { ticker: "LARGO", around: "2027-03-22", income: "5.00" }] }, { month: "2027-06", income: "12.50", payments: [{ ticker: "XYZ", around: "2027-06-01", income: "12.50" }] }],
    collected: [{ year: 2026, gross: "10.00", withheld: "1.00", net: "9.00" }, { year: 2025, gross: "4.00", withheld: "0.00", net: "4.00" }],
  };
  await page.route("**/api/v1/portfolio/dividends", (route) => route.fulfill({ json: data }));
  await login(page);
  await openTab(page, "Dividendos y depósitos");
  const card = page.getByRole("region", { name: "Lo que pagan tus acciones" });
  await expect(card.getByText("1 de 2 emisoras pagan")).toBeVisible();
  await expect(card.getByText("2.50%", { exact: true }).first()).toBeVisible();
  await expect(card.getByText("Cobrado en 2026")).toBeVisible();
  await card.getByText("Cuándo suelen pagar (2 meses)").click();
  await expect(card.getByText(/No son fechas anunciadas/)).toBeVisible();
  await expect(card.getByRole("row", { name: /marzo de 2027/ })).toContainText("LARGO cerca del 22: $5.00");
  await card.getByText("Ver cada emisora (1)").click();
  await card.getByText("Cobrado cada año (2)").click();
  await expect(card.getByRole("row", { name: /^XYZ/ })).toContainText("5.00%");
  await expect(card.getByText(/Sin dividendos en ese periodo: ABC/)).toBeVisible();
  for (const width of [320, 390, 1280]) {
    await page.setViewportSize({ width, height: 900 });
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
    for (const table of await card.locator(".tablewrap").all()) expect(await table.evaluate((el) => el.scrollWidth - el.clientWidth), `tabla a ${width} px`).toBeLessThanOrEqual(0);
    if (process.env.VER) await card.screenshot({ path: `${process.env.VER}/div${width}.png` });
  }
  data.not_evaluable = [{ ticker: "DEF", reason: "falta un año de cierres" }];
  data.yield_on_cost_pct = data.yield_pct = null; // incompleto: sin porcentaje del total
  await page.reload();
  await expect(card.getByText(/No evaluable: DEF \(falta un año de cierres\)/)).toBeVisible();
  await expect(card.getByText("—", { exact: true })).toHaveCount(2);
  expect(errors).toEqual([]);
});

test("la evolución detalla cada mes frente al S&P 500 y cabe en el celular", async ({ page }) => {
  const errors = watchErrors(page);
  const month = (name, gain, twr, index) => ({ month: name, gain, twr_pct: twr, index_pct: index });
  const [dec, jan, feb] = [month("2025-12", "1234567.89", "110.25", "1.00"), month("2026-01", "-20.00", "-3.10", "0.50"), month("2026-02", "0.00", null, "2.00")];
  const point = (date) => ({ date, value: "100.00", invested: "100.00" });
  const documented = {
    from: "2025-12-05", to: "2026-02-20", points: [point("2025-12-05"), point("2026-02-20")], start_value: "100.00", end_value: "100.00",
    bought: "0.00", sold: "0.00", income: "0.00", gain: "1234547.89", twr_pct: "103.73", money_pct: null, split_adjusted: "", annualized: false, reason: null,
    benchmark: { ticker: "VOO", points: [point("2025-12-05"), point("2026-02-20")], end_value: "103.00", gain: "3.00", twr_pct: "3.53", difference: "1234544.89", money_pct: null, reason: null },
    monthly: {
      years: [{ year: 2025, gain: "1234567.89", twr_pct: "110.25", index_pct: "1.00", months: [dec] }, { year: 2026, gain: "-20.00", twr_pct: "-3.10", index_pct: "2.51", months: [jan, feb] }],
      count: 2, positive: 1, compared: 2, beat_index: 1, best: dec, worst: jan,
    },
  };
  await page.route("**/api/v1/portfolio/history", (route) => route.fulfill({ json: { available: true, currency: "USD", documented, reports: [] } }));
  await login(page);
  await openTab(page, "Rendimiento");
  const card = page.getByRole("region", { name: "Evolución de tus acciones" });
  await expect(card.getByText(/Ganaste en 1 de 2 meses y le ganaste al S&P 500 en 1 de 2/)).toBeVisible();
  await expect(card.getByText(/no están completos: el periodo va del 5 dic 2025 al 20 feb 2026/)).toBeVisible();
  await card.getByText("Ver cada mes").click();
  const rows = card.getByRole("table", { name: "Resultado por año y por mes" }).getByRole("row");
  await expect(rows).toHaveText([/^Periodo/, /^2026.*3\.10/, /^feb.*—/, /^ene.*20\.00/, /^2025/, /^dic.*1,234,567\.89.*110\.25/]);
  for (const width of [320, 390, 1280]) {
    await page.setViewportSize({ width, height: 900 });
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
    const wrap = card.locator(".monthly .tablewrap");
    if (process.env.VER) await wrap.screenshot({ path: `${process.env.VER}/mestabla${width}.png` });
    expect(await wrap.evaluate((el) => el.scrollWidth - el.clientWidth), `tabla a ${width} px`).toBeLessThanOrEqual(0);
    if (process.env.VER) await card.locator(".monthly").screenshot({ path: `${process.env.VER}/mes${width}.png` });
  }
  documented.benchmark = { reason: "Sin comparación con el S&P 500." };
  await page.reload();
  await card.getByText("Ver cada mes").click();
  await expect(card.getByRole("columnheader", { name: "VOO" })).toHaveCount(0);
  expect(errors).toEqual([]);
});

test("el portafolio dice cuánto cambió en el día y no da un total a medias", async ({ page }) => {
  const errors = watchErrors(page);
  let day = { date: "2026-12-24", against: "2026-12-23", change: "-1234.50", pct: "-1.25", missing: [] };
  await page.route("**/api/v1/portfolio/dashboard*", async (route) => {
    const body = await (await route.fetch()).json();
    body.totals_by_currency.USD.day = day;
    // Dos filas fijas: el reporte de la base ficticia puede traer una sola emisora.
    body.positions = [["AAA", "-1234.50", "-1.25"], ["BBB", null, null]].map(([ticker, day_change, day_change_pct]) => ({ ...body.positions[0], ticker, day_change, day_change_pct }));
    await route.fulfill({ json: body });
  });
  await login(page);
  const summary = page.getByRole("region", { name: "Resumen" });
  await expect(summary.getByText("Cambio del día")).toBeVisible();
  await expect(summary.getByText("−$1,234.50 USD")).toBeVisible();
  await expect(summary.getByText(/1\.25\s?% · 24 dic 2026, frente al cierre del 23 dic 2026/)).toBeVisible();
  const table = page.getByRole("table", { name: "Posiciones" });
  await expect(table.getByRole("columnheader", { name: "Día" })).toBeVisible();
  await table.getByRole("button", { name: "Día" }).click();
  await expect(table.getByRole("row").nth(1)).toContainText("1.25");
  await expect(table.getByRole("row").nth(2)).toContainText("—");
  for (const width of [320, 390, 1280, 1366]) {
    await page.setViewportSize({ width, height: 900 });
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
    const wrap = page.locator(".data-table .tablewrap").filter({ has: table });
    expect(await wrap.evaluate((el) => el.scrollWidth - el.clientWidth), `tabla a ${width} px`).toBeLessThanOrEqual(0);
    if (process.env.VER) { await wrap.screenshot({ path: `${process.env.VER}/dia${width}.png` }); await summary.screenshot({ path: `${process.env.VER}/diares${width}.png` }); }
  }
  day = { ...day, change: null, pct: null, missing: ["AAA", "BBB", "CCC", "DDD"] };
  await page.reload();
  await expect(summary.getByText("Falta un cierre comparable de AAA, BBB, CCC y 1 más.")).toBeVisible();
  expect(errors).toEqual([]);
});

test("al abrir Portafolio se piden los cierres que falten, después de los precios y sin frenar la pantalla", async ({ page }) => {
  const asked = [];
  await page.route("**/api/v1/market/prices/refresh", async (route) => { await new Promise((r) => setTimeout(r, 1500)); asked.push("precios"); await route.fulfill({ json: { updated: 0 } }); });
  await page.route("**/api/v1/technical/portfolio-history-refresh", (route) => { asked.push(route.request().postDataJSON()); return route.fulfill({ status: 500, json: { detail: "caído" } }); });
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Posiciones", exact: true })).toBeVisible();
  await expect.poll(() => asked).toEqual(["precios", { auto: true }]);
  await expect(page.getByText("caído")).toHaveCount(0);
});

test("«Qué revisar hoy» junta los avisos, lleva a cada pantalla y no aparece si no hay ninguno", async ({ page }) => {
  let reply = { json: { move_pct: "5", items: [
    { kind: "alert", id: 1, title: "AAA en 101", text: "Está sobre tu alerta de 90. Precio de hace 2 h (YAHOO_UNOFFICIAL).", triggered_at: null },
    { kind: "policy", type: "industry", subject: "Semiconductores", weight_pct: "35.4", limit_pct: "30" },
    { kind: "policy", type: "min_cash", subject: "CASH", weight_pct: "0", limit_pct: "5" },
    { kind: "policy_review", since: "2026-01-10", months: 6 },
    { kind: "decision_review", id: 7, ticker: "CCC", conclusion: "RESEARCH", since: "2026-03-10", note: "Leer su informe anual." },
    { kind: "move", ticker: "BBB", pct: "-7.25", change: "-70.5", currency: "USD", date: "2026-06-10" },
    { kind: "difference", account: 1, as_of: "2026-06-09T18:00:00Z", rows: ["AAA", "BBB", "CCC", "DDD"].map((ticker, i) => ({ ticker, quantity_diff: i ? "-1.5" : "0.25" })) },
    { kind: "dividend_tax", month: "2026-05-01", due: "2026-06-17", tax_mxn: null },
    { kind: "year_end", year: 2026, gained_mxn: "500", losses_mxn: "-300", count: 1 },
  ] } };
  await page.route("**/api/v1/portfolio/attention", (route) => route.fulfill(reply));
  await page.goto("/");
  const section = page.getByRole("region", { name: "Qué revisar hoy" });
  await expect(section.getByRole("listitem")).toHaveCount(9);
  for (const text of [
    "AAA en 101", "Semiconductores: arriba de tu máximo", "Es el 35.4 % de tu portafolio; tu límite es 30 %.", "Efectivo por debajo de tu mínimo",
    "La guardaste el 10 ene 2026 y pediste revisarla cada 6 meses. Si sigue igual, guárdala otra vez.",
    "Pediste volver a ver CCC", "El 10 mar 2026 anotaste «Investigar»: Leer su informe anual.",
    "En su sesión del 10 jun 2026: −$70.50 USD en lo que tienes.", "AAA (0.25 más en el reporte), BBB (1.5 menos en el reporte), CCC (1.5 menos en el reporte) y 1 más",
    "Por lo cobrado en mayo de 2026: falta un tipo de cambio para calcularlo.", "$300.00 MXN de pérdidas sin vender en 1 emisora.",
  ]) await expect(section.getByText(text)).toBeVisible();
  await expect(section.getByText(/^BBB bajó 7\.\d %$/)).toBeVisible();
  await expect(section.getByRole("link", { name: "Ver BBB" })).toHaveAttribute("href", "/accion/BBB");
  for (const width of [320, 390, 1280]) {
    await page.setViewportSize({ width, height: 900 });
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth), `página a ${width} px`).toBeLessThanOrEqual(0);
    if (process.env.VER) await section.screenshot({ path: `${process.env.VER}/avisos${width}.png` });
  }
  reply = { json: { move_pct: "5", items: [] } };
  await page.reload();
  await expect(page.getByRole("heading", { name: "Posiciones", exact: true })).toBeVisible();
  await expect(section).toHaveCount(0);
  reply = { status: 500, json: { detail: "caído" } };
  await page.reload();
  await expect(page.getByText("No se pudo comprobar si hay algo que revisar hoy.")).toBeVisible();
});

test("cada acción se compara con el mismo dinero en el S&P 500 y dice cuándo no se puede", async ({ page }) => {
  const errors = watchErrors(page);
  const row = (ticker, held, total, index, versus) => ({
    ticker, held, realized: held ? "0.00" : total, unrealized: held ? total : "0.00", dividends: "0.00", total, total_pct: "2.00", index, versus,
    estimated: false, bought: "12345.67", currency: "USD", price_at: "2026-12-24T21:00:00Z",
  });
  const usd = {
    totals: { realized: "-20.00", unrealized: "1234.50", dividends: "0.00", total: "1214.50", bought: "24691.34", total_pct: "4.92", compared: "1214.50", index: "1300.00", versus: "-85.50" },
    rows: [row("XYZ", true, "1234.50", "1000.00", "234.50"), row("OLD", false, "-20.00", "300.00", "-320.00")],
    unpriced: [], price_at: "2026-12-24T21:00:00Z", fund: { ticker: "VOO", as_of: "2026-12-24", reason: null, other_day: ["XYZ"] },
  };
  await page.route("**/api/v1/portfolio/results", (route) => route.fulfill({ json: { by_currency: { USD: usd } } }));
  await login(page);
  await openTab(page, "Rendimiento");
  const card = page.getByRole("region", { name: "Cuánto has ganado con cada acción" });
  await expect(card.getByText("−$85.50")).toBeVisible();
  await expect(card.getByText("al 24 dic 2026: tú +$1,214.50; VOO +$1,300.00")).toBeVisible();
  await expect(card.getByText(/1 de 2 superan al S&P 500\./)).toBeVisible();
  await expect(card.getByText(/Los dos se miden al cierre del 24 dic 2026.*XYZ: sin cierre de ese día/)).toBeVisible();
  await card.getByText("Ver cada emisora (2; tienes 1)").click();
  for (const width of [320, 390, 768, 1024, 1280, 1366]) {
    await page.setViewportSize({ width, height: 900 });
    await expect(card.getByRole("row", { name: /OLD/ }).getByText(/−\$320\.00/).filter({ visible: true })).toHaveCount(1);
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth), `página a ${width} px`).toBeLessThanOrEqual(0);
    expect(await card.locator(".tablewrap").evaluate((e) => e.scrollWidth - e.clientWidth), `tabla a ${width} px`).toBeLessThanOrEqual(0);
    if (process.env.VER) await card.screenshot({ path: `${process.env.VER}/indice${width}.png` });
  }
  usd.fund = { ticker: null, as_of: null, reason: "faltan cierres de VOO desde tu primera compra; ábrelo en Técnico para descargarlos" };
  usd.totals.index = usd.totals.versus = null;
  usd.rows = usd.rows.map((r) => ({ ...r, index: null, versus: null }));
  await page.reload();
  await expect(card.getByText(/Sin comparación con el S&P 500: faltan cierres de VOO/)).toBeVisible();
  await expect(card.getByText(/superan al S&P 500/)).toHaveCount(0);
  await expect(card.getByText("+4.92% de todo lo que compraste")).toBeVisible();
  expect(errors).toEqual([]);
});

test("dice dónde está cada precio en su año y a cuánto se recupera el costo", async ({ page }) => {
  const errors = watchErrors(page);
  const row = (ticker, extra) => ({
    ticker, currency: "USD", price: "1080.00", date: "2026-12-24", reason: null, high: "1200.00", high_date: "2026-10-01", low: "900.00", low_date: "2026-03-02",
    from_high_pct: "-10.00", from_low_pct: "20.00", place_pct: "60.00", since: "2025-12-26", complete: true, provider: "YAHOO_UNOFFICIAL",
    average_cost: "1347.00", break_even: "1350.38", to_break_even_pct: "25.04", fee_pct: "0.25", fee_year: 2026, ...extra,
  });
  const rows = [
    row("NEAR", { from_high_pct: "-1.20", place_pct: "96.00", break_even: "900.00", to_break_even_pct: "-16.67", complete: false, since: "2026-08-03" }),
    row("FAR"),
    { ticker: "NEW", currency: "USD", price: "10.00", date: "2026-12-24", reason: "faltan cierres guardados", provider: null, average_cost: "9.00", break_even: "9.02", to_break_even_pct: "-9.80", fee_pct: "0.25", fee_year: 2026 },
  ];
  await page.route("**/api/v1/portfolio/price-range", (route) => route.fulfill({ json: { rows } }));
  await page.goto("/");
  const card = page.getByRole("region", { name: "Dónde está el precio de cada acción" });
  await expect(card.getByText("A 5% o menos de su máximo: NEAR.")).toBeVisible();
  await expect(card.getByText("La más lejos de su máximo: FAR, 10.00% abajo.")).toBeVisible();
  await expect(card.getByText("1 de 3 está por debajo de tu costo. La que más tendría que subir: FAR, 25.04%.")).toBeVisible();
  await expect(card.getByText(/Sin rango: NEW \(faltan cierres guardados\)\. Con menos de 52 semanas de historial: NEAR \(desde el 3 ago 2026\)/)).toBeVisible();
  await card.getByText("Ver cada emisora (3)").click();
  await expect(card.getByRole("rowheader")).toHaveText([/^FAR/, /^NEAR/, /^NEW/]);
  await card.getByRole("button", { name: "Desde el máximo" }).click();
  await expect(card.getByRole("rowheader")).toHaveText([/^NEAR/, /^FAR/, /^NEW/]); // sin rango, siempre al final
  await expect(card.getByRole("row", { name: /^FAR/ })).toContainText("tiene que subir 25.04%");
  await expect(card.getByRole("row", { name: /^NEAR/ })).toContainText("16.67% debajo del precio actual");
  for (const width of [320, 390, 1280]) {
    await page.setViewportSize({ width, height: 900 });
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
    expect(await card.locator(".tablewrap").evaluate((e) => e.scrollWidth - e.clientWidth), `tabla a ${width} px`).toBeLessThanOrEqual(0);
    if (process.env.VER) await card.screenshot({ path: `${process.env.VER}/rango${width}.png` });
  }
  expect(errors).toEqual([]);
});

test("la ficha muestra el rango del año y el precio en que recuperas tu costo", async ({ page }) => {
  await page.route("**/api/v1/research/sheet?*", async (route) => {
    const response = await route.fetch();
    const data = await response.json();
    data.range = {
      ticker: "AAA", currency: "USD", price: "80.00", date: "2026-12-24", reason: null, high: "100.00", high_date: "2026-10-01", low: "75.00", low_date: "2026-03-02",
      from_high_pct: "-20.00", from_low_pct: "6.67", place_pct: "20.00", since: "2025-12-26", complete: true, provider: "YAHOO_UNOFFICIAL",
      average_cost: "100.00", break_even: "100.25", to_break_even_pct: "25.31", fee_pct: "0.25", fee_year: 2026,
    };
    await route.fulfill({ response, json: data });
  });
  await page.goto("/accion/AAA");
  const section = page.getByRole("region", { name: "Dónde está el precio" });
  await expect(section).toContainText("$100.25 tiene que subir 25.31%", { timeout: 30_000 });
  await expect(section).toContainText("−20.00%");
  await expect(section).toContainText("con 0.25% de comisión al vender, lo que te han cobrado en 2026");
  await page.setViewportSize({ width: 320, height: 900 });
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
  if (process.env.VER) await section.screenshot({ path: `${process.env.VER}/rangoficha.png` });
  await page.setViewportSize({ width: 1280, height: 900 }); // en escritorio la barra empieza donde empieza su cifra
  expect(await section.locator(".range-bar").evaluate((bar) => Math.round(bar.getBoundingClientRect().left - bar.parentElement.getBoundingClientRect().left))).toBe(0);
});

test("seguir una emisora: se agrega por símbolo, muestra lo que falta y se quita", async ({ page }) => {
  const errors = watchErrors(page);
  await page.goto("/");
  const card = page.getByRole("region", { name: "En seguimiento" });
  await expect(card.getByText(/Aún no sigues ninguna/)).toBeVisible();
  await card.getByLabel("Símbolo").fill("noexiste");
  await card.getByRole("button", { name: "Seguir", exact: true }).click();
  await expect(card.getByRole("alert")).toContainText("No conozco NOEXISTE");
  await card.getByLabel("Símbolo").fill("aaa");
  await card.getByRole("button", { name: "Seguir", exact: true }).click();
  await expect(card.getByRole("row", { name: /AAA/ })).toContainText("La tienes");
  await expect(card.getByRole("alert")).toHaveCount(0);

  await card.getByRole("link", { name: "AAA" }).click();
  const follow = page.getByRole("button", { name: "Seguir AAA" });
  await expect(follow).toHaveAttribute("aria-pressed", "true", { timeout: 30_000 });
  await follow.click();
  await expect(follow).toHaveAttribute("aria-pressed", "false");
  await page.goto("/");
  await expect(card.getByText(/Aún no sigues ninguna/)).toBeVisible();
  expect(errors.filter((e) => !/400/.test(e))).toEqual([]); // el símbolo desconocido responde 400 a propósito
});

test("la lista de seguimiento cabe en el celular y dice qué cierres están atrasados", async ({ page }) => {
  const row = (ticker, id, extra) => ({
    instrument_id: id, ticker, name: ticker, currency: "USD", held: false, sheet: true, followed_on: "2026-11-03", provider: "YAHOO_UNOFFICIAL", price: "1234.56", date: "2026-12-24",
    stale: false, reason: null, high: "1500.00", low: "1000.00", from_high_pct: "-17.70", place_pct: "46.91", since: "2025-12-24", complete: true, day_pct: "-1.25", since_pct: "12.34", ...extra,
  });
  const rows = [
    row("GOOD", 1, { alerts: ["1100.0000", "1600.0000"] }), row("LATE", 2, { date: "2026-11-30", stale: true, day_pct: null, complete: false, since: "2026-08-03" }),
    row("NONE", 3, { price: null, date: undefined, reason: "no hay cierres guardados", place_pct: null, day_pct: null, since_pct: null, provider: null, sheet: false }),
  ];
  await page.route("**/api/v1/portfolio/watchlist", (route) => route.fulfill({ json: { rows } }));
  await page.goto("/");
  const card = page.getByRole("region", { name: "En seguimiento" });
  await expect(card.getByText(/Cierres entre el 30 nov 2026 y el 24 dic 2026, de Yahoo.*Con cierres atrasados: LATE \(30 nov 2026\)\. Sin rango: NONE \(no hay cierres guardados\)\./)).toBeVisible();
  await expect(card.getByRole("row", { name: /GOOD/ })).toContainText("Alerta en $1,100.00, $1,600.00");
  await expect(card.getByRole("link", { name: "NONE" })).toHaveAttribute("href", "/tecnico?ticker=NONE");
  for (const width of [320, 390, 1280]) {
    await page.setViewportSize({ width, height: 900 });
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
    expect(await card.locator(".tablewrap").evaluate((e) => e.scrollWidth - e.clientWidth), `tabla a ${width} px`).toBeLessThanOrEqual(0);
    if (process.env.VER) await card.screenshot({ path: `${process.env.VER}/sigo${width}.png` });
  }
});

test("año por año: cada ficha con su dinero, su periodo y sus avisos", async ({ page }) => {
  const errors = watchErrors(page);
  const year = (year, extra = {}) => ({ year, estimated: 0, deposits: "12345.67", withdrawals: "0.00", net: "12345.67", bought: "98765.43", sold: "4321.00", dividends: "12.30", fees: "45.60", realized: "-210.00", gain: "1500.00", twr_pct: "12.50", index_pct: "9.10", ...extra });
  let body = { USD: { years: [year(2026, { estimated: 2 }), year(2025), year(2024, { gain: null, twr_pct: null, index_pct: null })], from: "2025-02-10", to: "2026-11-25", pending: 3 } };
  await page.route("**/api/v1/portfolio/by-year", (route) => (body ? route.fulfill({ json: body }) : route.fulfill({ status: 500, json: { detail: "Falla de prueba." } })));
  await login(page);
  await openTab(page, "Rendimiento");
  const card = page.getByRole("region", { name: "Año por año" });
  const now = card.getByRole("article", { name: "2026" });
  await expect(now).toContainText("+12.50%; el S&P 500, +9.10%");
  await expect(now).toContainText(/hasta el 25 nov/);
  await expect(now).toContainText("Incluye 2 movimientos estimados");
  await expect(card.getByRole("article", { name: "2025" })).toContainText(/desde el 10 feb/);
  await expect(card.getByRole("article", { name: "2024" })).not.toContainText("Resultado de tus acciones"); // sin dato no se enseña una cifra
  await expect(card).toContainText("no incluyen 3 operaciones de tus PDF");
  for (const width of [320, 390, 1280]) {
    await page.setViewportSize({ width, height: 900 });
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth), `página a ${width} px`).toBeLessThanOrEqual(0);
    for (const box of await card.locator("article").all()) expect(await box.evaluate((e) => e.scrollWidth - e.clientWidth), `ficha a ${width} px`).toBeLessThanOrEqual(0);
    if (process.env.VER) await card.screenshot({ path: `${process.env.VER}/anio${width}.png` });
  }
  expect(errors).toEqual([]);
  body = null;
  await page.reload();
  await expect(page.getByText("No se pudo cargar tu resumen por año: Falla de prueba.")).toBeVisible();
});

test("las posiciones van justo después del resumen y cada pestaña se conserva al recargar", async ({ page }) => {
  const errors = watchErrors(page);
  await page.route("**/api/v1/portfolio/attention", (route) => route.fulfill({ json: { items: [{ kind: "tax_return", year: 2025 }] } }));
  await login(page);
  const summary = page.getByRole("region", { name: "Resumen" });
  const positions = page.getByRole("region", { name: "Posiciones", exact: true });
  const notices = page.getByRole("region", { name: "Qué revisar hoy" });
  const top = async (box) => (await box.boundingBox()).y;
  await expect(notices).toBeVisible();
  expect(await top(summary)).toBeLessThan(await top(positions));
  expect(await top(positions)).toBeLessThan(await top(notices));
  await page.getByRole("link", { name: "1 aviso por revisar" }).click();
  await expect(notices).toBeInViewport();
  await openTab(page, "Dividendos y depósitos");
  await expect(positions).toHaveCount(0);
  await expect(page).toHaveURL(/\?ver=dividendos$/);
  await page.reload();
  await expect(page.getByRole("button", { name: "Dividendos y depósitos", exact: true })).toHaveAttribute("aria-pressed", "true");
  await openTab(page, "Posiciones");
  await expect(positions).toBeVisible();
  await expect(page).toHaveURL(/\/$/);
  expect(errors).toEqual([]);
});

test("las posiciones se filtran por emisora, resultado, sector y cifras, y el CSV baja lo que se ve", async ({ page }) => {
  const errors = watchErrors(page);
  const rows = [["AAA", "10", "5", "300", "1"], ["BBB", "-50", "-20", "200", "-2"], ["CCC", "-8", "-4", "100", "0.5"], ["DDD", null, null, "50", null]];
  await page.route("**/api/v1/portfolio/dashboard*", async (route) => {
    const body = await (await route.fetch()).json();
    body.positions = rows.map(([ticker, unrealized_pnl, unrealized_pct, market_value, day_change_pct]) => ({ ...body.positions[0], ticker, unrealized_pnl, unrealized_pct, market_value, day_change_pct }));
    await route.fulfill({ json: body });
  });
  await page.route("**/api/v1/portfolio/price-range", (route) => route.fulfill({ json: { rows: [["AAA", "Semiconductores"], ["BBB", "Software"], ["CCC", "Software"]].map(([ticker, sector]) => ({
    ticker, currency: "USD", price: "110", sector, reason: "sin historial", from_high_pct: null, break_even: null, to_break_even_pct: null })) } }));
  await login(page);
  const region = page.getByRole("region", { name: "Posiciones", exact: true });
  const tickers = () => region.getByRole("rowheader").allTextContents();
  await expect.poll(tickers).toEqual(["AAA", "BBB", "CCC", "DDD"]);
  await expect(region.getByRole("button", { name: "Quitar filtros" })).toHaveCount(0);

  await region.getByRole("button", { name: "Con pérdida" }).click();
  expect(await tickers()).toEqual(["BBB", "CCC"]);
  await expect(region.getByText("2 de 4 · valor $300.00 · ganancia −$58.00")).toBeVisible();
  await region.getByText("Más filtros").click();
  await region.getByLabel("Condición").selectOption("max");
  await region.getByLabel("Valor", { exact: true }).fill("-10");
  await region.getByRole("button", { name: "Añadir condición" }).click();
  expect(await tickers()).toEqual(["BBB"]);
  await page.keyboard.press("Escape");
  await expect(region.getByLabel("Condición")).toBeHidden();
  const download = page.waitForEvent("download");
  await region.getByRole("button", { name: "Descargar CSV" }).click();
  expect((await readFile(await (await download).path(), "utf8")).trim().split("\r\n")).toHaveLength(2);
  await region.getByRole("button", { name: "Quitar Ganancia % ≤ −10 %" }).click();
  expect(await tickers()).toEqual(["BBB", "CCC"]);
  await region.getByRole("button", { name: "Quitar filtros" }).click();

  await region.getByRole("combobox", { name: "Sector" }).selectOption("Semiconductores");
  expect(await tickers()).toEqual(["AAA"]);
  await region.getByLabel("Buscar emisora").fill("bbb");
  await expect(region.getByText("Ninguna posición cumple estos filtros.")).toBeVisible();
  await region.getByRole("button", { name: "Quitar filtros" }).click();
  expect(await tickers()).toEqual(["AAA", "BBB", "CCC", "DDD"]);

  // Con todas las columnas no se corta ninguna a este ancho, y cada panel cabe en la pantalla.
  for (const width of [1526, 1280, 820, 375, 320]) {
    await page.setViewportSize({ width, height: 900 });
    for (const name of ["Más filtros", "Columnas"]) {
      await region.getByText(name, { exact: true }).click();
      const panel = region.locator(".drop-panel[open] > :not(summary)");
      const box = await panel.boundingBox();
      const area = await region.boundingBox();
      expect(box.x, `${name} a ${width} px`).toBeGreaterThanOrEqual(area.x - 1);
      expect(box.x + box.width, `${name} a ${width} px`).toBeLessThanOrEqual(area.x + area.width + 1);
      if (width === 1526 && name === "Columnas") {
        for (const extra of ["Sector", "Costo total", "Cambio del día", "Desde su máximo", "Recuperas tu costo en"]) await region.getByRole("checkbox", { name: extra }).check();
        expect(await region.locator(".tablewrap").evaluate((e) => e.scrollWidth - e.clientWidth)).toBeLessThanOrEqual(0);
      }
      await page.keyboard.press("Escape");
    }
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth), `página a ${width} px`).toBeLessThanOrEqual(0);
  }
  expect(errors).toEqual([]);
});
