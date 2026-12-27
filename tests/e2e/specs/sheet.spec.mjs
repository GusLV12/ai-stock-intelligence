import { expect, test } from "@playwright/test";
import { watchErrors } from "./helpers.mjs";

test("desde el portafolio se abre la ficha de una acción", async ({ page }) => {
  const errors = watchErrors(page);
  await page.goto("/");
  const link = page.getByRole("table").getByRole("link", { name: "AAA", exact: true });
  const ticker = "AAA";
  await link.click();
  // El servidor de desarrollo compila la ficha la primera vez que se abre: con la PC ocupada pasa de 5 s.
  await expect(page).toHaveURL(new RegExp(`/accion/${ticker}$`), { timeout: 30_000 });
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(ticker);
  for (const name of ["Tu posición", "Precio y señales", "Rendimiento", "Múltiplos", "Valuaciones y tesis", "Tus movimientos"]) {
    await expect(page.getByRole("heading", { name })).toBeVisible();
  }
  await expect(page.getByRole("img", { name: "Precio de cierre del último año" })).toBeVisible();
  const multiples = page.getByRole("region", { name: "Múltiplos" });
  for (const name of ["P/E", "P/B", "ROE (%)"]) { // con estados cargados, ninguno sale vacío
    await expect(multiples.locator("div", { has: page.getByText(name, { exact: true }) }).locator("dd")).toHaveText(/\d/);
  }
  expect(errors).toEqual([]);
});

test("los comparables muestran las emisoras del mismo giro y la mediana", async ({ page }) => {
  const errors = watchErrors(page);
  await page.route("**/api/v1/research/sheet?*", async (route) => {
    const response = await route.fetch();
    const data = await response.json();
    const row = (ticker, pe, id) => ({ instrument_id: id, ticker, reason: null, fiscal_year: 2024, stale: false, pe: "99.00", recent: { basis: "TTM", period_end: "2026-09-30", pe, ps: "2.00" } });
    data.comparables = {
      group: "Semiconductores", min_for_median: 3, median: { pe: "99.00" }, median_recent: { pe: "20.00" },
      rows: [row("PEERA", "10.00", 901), row("PEERB", "20.00", 902), row("PEERC", "60.00", 903), { instrument_id: 904, ticker: "PEERD", reason: "Sin estados financieros cargados." }],
    };
    await route.fulfill({ response, json: data });
  });
  await page.goto("/accion/AAA");
  const peers = page.getByRole("region", { name: "Comparables" });
  await expect(peers.getByRole("link", { name: "PEERB" })).toBeVisible();
  await expect(peers.getByRole("row", { name: /Mediana sin AAA/ })).toContainText("20.00");
  await expect(peers.getByRole("row", { name: /PEERB/ })).toContainText(/12 meses al 30 sept? 2026.*20\.00/);
  await expect(peers).toContainText("PEERD (sin estados financieros cargados)");
  await expect(peers).toContainText("No significa".toLowerCase());
  await page.setViewportSize({ width: 375, height: 800 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  expect(errors).toEqual([]);
});

test("la ficha de una emisora vendida conserva lo que ganaste", async ({ page }) => {
  await page.route("**/api/v1/research/sheet?*", async (route) => {
    const response = await route.fetch();
    const data = await response.json();
    data.position = { ...data.position, held: null };
    data.result = { ticker: "AAA", currency: "USD", held: false, estimated: true, realized: "30.00", unrealized: "0.00", dividends: "1.50", total: "31.50", bought: "100.00", total_pct: "31.50", price_at: null };
    await route.fulfill({ response, json: data });
  });
  await page.goto("/accion/AAA");
  await expect(page.getByText("No tienes esta emisora.")).toBeVisible();
  const section = page.getByRole("region", { name: "Lo que has ganado" });
  await expect(section).toContainText("+$31.50");
  await expect(section).toContainText("Incluye compras o ventas estimadas");
  await expect(section.getByText("Sin vender")).toHaveCount(0);
  if (process.env.VER) await section.screenshot({ path: `${process.env.VER}/ficha.png` });
});

test("el rendimiento separa precio, dividendos y S&P 500", async ({ page }) => {
  await page.route("**/api/v1/research/sheet?*", async (route) => {
    const response = await route.fetch();
    const data = await response.json();
    data.performance = { reason: null, as_of: "2026-12-18", since: "2023-10-02", provider: "YAHOO_UNOFFICIAL", index: "VOO", missing: ["5 años"], rows: [
      { label: "1 mes", from: "2026-11-18", price_pct: "-4.10", total_pct: "-3.60", annual_pct: null, index_pct: "1.20" },
      { label: "3 años", from: "2023-12-18", price_pct: "30.00", total_pct: "42.10", annual_pct: "12.43", index_pct: null }] };
    await route.fulfill({ response, json: data });
  });
  await page.goto("/accion/AAA");
  const section = page.getByRole("region", { name: "Rendimiento" });
  await expect(section.getByRole("row", { name: /3 años/ })).toContainText("12.43");
  await expect(section.getByRole("row", { name: /1 mes/ })).toContainText("—");
  await expect(section).toContainText("Sin historial suficiente para: 5 años");
  for (const width of [375, 1280]) {
    await page.setViewportSize({ width, height: 900 });
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await section.scrollIntoViewIfNeeded();
    await expect(section.getByRole("columnheader", { name: "Con dividendos" })).toBeInViewport({ ratio: 0.99 });
    if (process.env.VER) await section.screenshot({ path: `${process.env.VER}/rend${width}.png` });
  }
});

test("la ficha muestra los resultados anuales de la empresa y caben en el celular", async ({ page }) => {
  const errors = watchErrors(page);
  await page.route("**/api/v1/research/sheet?*", async (route) => {
    const response = await route.fetch();
    const data = await response.json();
    const year = (fiscal_year, revenue, net_income) => ({ fiscal_year, period_end: `${fiscal_year}-12-31`, currency: "TWD", source: "YAHOO_UNOFFICIAL", revenue, net_income, free_cash_flow: null, net_debt: "-1548700000000", operating_margin: "0.5082", roic: "0.449", cash_conversion: null, dilution: "0.0123", debt_years: "1.44", current_ratio: "1.3" });
    data.financials = [year(2025, "3900000000000", "1697600000000"), year(2024, "2900000000000", "-5000000")];
    await route.fulfill({ response, json: data });
  });
  await page.setViewportSize({ width: 320, height: 800 });
  await page.goto("/accion/AAA");
  const section = page.getByRole("region", { name: "Resultados de la empresa" });
  await expect(section.getByRole("row", { name: /^2025/ })).toContainText("3,900.0");
  await expect(section).toContainText("Miles de millones de TWD");
  await expect(section).toContainText("Yahoo (no oficial)");
  const quality = page.getByRole("region", { name: "Calidad del negocio" });
  await expect(quality.getByRole("row", { name: /^2025/ })).toHaveText(/50\.8%44\.9%—\+1\.2%/);
  await expect(quality).toContainText("Deuda en 2025: tardaría 1.4 años en pagarla");
  await expect(quality).toContainText("tenía 1.30 en activos de corto plazo por cada 1.00");
  for (const table of [section, quality]) expect(await table.locator(".tablewrap").evaluate((e) => e.scrollWidth <= e.clientWidth)).toBe(true);
  if (process.env.VER) await quality.screenshot({ path: `${process.env.VER}/calidad320.png` });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  expect(errors).toEqual([]);
});

test("el resumen reúne lo de la ficha y guarda tu conclusión", async ({ page }) => {
  const errors = watchErrors(page);
  let real = true;
  await page.route("**/api/v1/research/sheet?*", async (route) => {
    const response = await route.fetch();
    const data = await response.json();
    if (!real) {
      data.decision = { ...data.decision,
        value: { id: 1, date: "2026-12-01", central: "120", low: "92", high: "145", margin: "0.25", upside: "0.3333" },
        trend: { date: "2026-12-24", stale: true, provider: "YAHOO_UNOFFICIAL", sessions: 260, average: 100, from_average: -0.0512, rsi: 41.6 },
        place: { weight: "0.124", sector: "Semiconductores", sector_weight: "0.354", has_policy: true, limit: "10", excluded: false, breaches: [{ type: "position", subject: "AAA", weight_pct: "12.4", limit_pct: "10" }, { type: "industry", subject: "Semiconductores", weight_pct: "35.4", limit_pct: "30" }] },
      };
    }
    await route.fulfill({ response, json: data });
  });
  await page.goto("/accion/AAA");
  const section = page.getByRole("region", { name: "Resumen para decidir" });
  await expect(section).toContainText("AAA pesa");
  await section.getByLabel("Qué harás").selectOption("RESEARCH");
  await section.getByLabel("Volver a verla").selectOption("3");
  const why = `Revisar su deuda ${Date.now()}`;
  await section.getByLabel("Por qué").fill(why);
  await section.getByRole("button", { name: "Guardar conclusión" }).click();
  await expect(section.getByRole("status")).toContainText("Te la recordará el");
  await expect(section.getByLabel("Por qué")).toHaveValue("");
  real = false;
  await page.reload();
  await expect(section.getByRole("listitem").filter({ hasText: why })).toContainText("Investigar"); // sigue ahí: se guardó de verdad
  for (const text of [
    "con un rango de $92.00 a $145.00", "El precio está 25.00 % por debajo de ese valor.",
    "Cerró 5.12 % por debajo de su media de 200 sesiones. RSI de 14 sesiones: 42. Cierre del 24 dic 2026, atrasado",
    "AAA pesa 12.40 % y su sector (semiconductores), 35.40 %. Pasas tu máximo en AAA (10.00 %) y Semiconductores (30.00 %).",
  ]) await expect(section).toContainText(text);
  for (const width of [320, 390, 1280]) {
    await page.setViewportSize({ width, height: 900 });
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth), `ficha a ${width} px`).toBeLessThanOrEqual(0);
    if (process.env.VER) await section.screenshot({ path: `${process.env.VER}/decidir${width}.png` });
  }
  await section.getByRole("link", { name: "Simular una compra o venta" }).click();
  await expect(page.getByRole("tab", { name: "Simular operación" })).toHaveAttribute("aria-selected", "true", { timeout: 30_000 });
  await expect(page.getByLabel("Emisora", { exact: true })).toHaveValue("AAA");
  expect(errors).toEqual([]);
});

test("los múltiplos de la ficha usan los últimos 12 meses y dicen el del ejercicio", async ({ page }) => {
  const errors = watchErrors(page);
  await page.route("**/api/v1/research/sheet**", async (route) => {
    const response = await route.fetch();
    const body = await response.json();
    body.multiples = { ...body.multiples, reason: null, fiscal_year: 2025, period_end: "2025-12-31", pe: "28.70", recent: { ...body.multiples.recent, basis: "TTM", period_end: "2026-10-31", balance_end: "2026-07-31", source: "YAHOO_UNOFFICIAL", pe: "15.10" } };
    await route.fulfill({ response, json: body });
  });
  await page.goto("/accion/AAA");
  const card = page.getByRole("region", { name: "Múltiplos" });
  await expect(card.locator("dd").first()).toHaveText("15.10");
  await expect(card).toContainText(/últimos 12 meses, al 31 oct 2026, y su balance del 31 jul 2026/);
  await expect(card).toContainText(/ejercicio 2025, cerrado el 31 dic 2025, el P\/E es 28\.70/);
  await expect(page.getByRole("region", { name: "Resumen para decidir" })).toContainText(/P\/E 15\.10.*Últimos 12 meses/);
  expect(errors).toEqual([]);
});
