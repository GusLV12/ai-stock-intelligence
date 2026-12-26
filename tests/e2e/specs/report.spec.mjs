import { expect, test } from "@playwright/test";
import { login, watchErrors } from "./helpers.mjs";

const SECTIONS = ["Resumen", "Rendimiento de tus acciones", "Posiciones", "Exposición", "Riesgo del último año", "Valuaciones guardadas", "Fuentes y límites"];

test("informe: todas las secciones y un PDF en carta vertical, legible con el tema oscuro", async ({ page }) => {
  const errors = watchErrors(page);
  await page.emulateMedia({ colorScheme: "dark" });
  await page.setViewportSize({ width: 390, height: 844 });
  await login(page);
  await page.getByRole("link", { name: "Informe en PDF" }).click();
  await expect(page.getByRole("heading", { name: "Informe de cartera", level: 1 })).toBeVisible();
  for (const name of SECTIONS) await expect(page.getByRole("heading", { name, exact: true })).toBeVisible();
  const positions = page.getByRole("table", { name: "Posiciones" });
  expect(await positions.getByRole("row").count()).toBeGreaterThan(1);
  await expect(page.getByText(/^No disponible:/)).toHaveCount(0);
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);

  // El navegador propone el título como nombre del archivo; después vuelve el normal.
  const before = await page.title();
  await page.evaluate(() => { window.print = () => { window.printedAs = document.title; }; });
  await page.getByRole("button", { name: "Guardar como PDF" }).click();
  expect(await page.evaluate(() => window.printedAs)).toMatch(/^Informe de cartera \d{4}-\d{2}-\d{2}$/);
  expect(await page.title()).toBe(before);

  await page.emulateMedia({ media: "print", colorScheme: "dark" });
  await expect(page.getByRole("button", { name: "Guardar como PDF" })).toBeHidden();
  await expect(page.locator(".sidebar")).toBeHidden();
  const color = await positions.getByRole("cell").first().evaluate((el) => getComputedStyle(el).color);
  expect(Math.max(...color.match(/\d+/g).slice(0, 3).map(Number))).toBeLessThan(120); // texto oscuro sobre papel blanco
  const pdf = await page.pdf({ preferCSSPageSize: true, path: process.env.VER ? `${process.env.VER}/informe.pdf` : undefined });
  expect(pdf.toString("latin1")).toMatch(/\/MediaBox \[0 0 612 792\]/);
  expect(errors).toEqual([]);
});

test("informe: una sección que falla lo dice y no oculta las demás", async ({ page }) => {
  await page.route("**/api/v1/portfolio/risk*", (route) => route.fulfill({ status: 500, json: { detail: "Falla de prueba." } }));
  await page.route("**/api/v1/valuations/fair-value", (route) => route.fulfill({ json: [
    { id: 3, instrument: 1, ticker: "AAA", label: "nueva", evaluable: true, central_value: "120.5", market_price: "100", margin_of_safety_base: "0.170124", created_at: "2026-12-01T18:00:00Z" },
    { id: 2, instrument: 1, ticker: "AAA", label: "vieja", evaluable: true, central_value: "99.99", market_price: "100", margin_of_safety_base: "0", created_at: "2026-11-01T18:00:00Z" },
    { id: 1, instrument: null, ticker: null, label: "Mi idea", evaluable: false, central_value: null, market_price: null, margin_of_safety_base: null, created_at: "2026-10-01T18:00:00Z" },
  ] }));
  await page.goto("/informe");
  await expect(page.getByText("No disponible: Falla de prueba.")).toBeVisible();
  const table = page.getByRole("table", { name: "Última valuación de cada emisora" });
  await expect(table.getByRole("row", { name: /^AAA/ })).toHaveCount(1);
  await expect(table.getByRole("row", { name: /^AAA/ })).toContainText("120.50");
  await expect(table.getByRole("row", { name: /^Mi idea/ })).toContainText("No evaluable");
  await expect(page.getByRole("table", { name: "Posiciones" })).toBeVisible();
});

test("informe: dice qué operaciones de los PDF cuenta y cuáles no", async ({ page }) => {
  const documented = {
    from: "2026-06-01", to: "2026-06-03", gain: "10.00", income: "0.00", money_pct: null, twr_pct: "1.00", annualized: false, reason: null,
    from_pdf: { count: 1, tickers: "AAA" }, not_counted: { count: 2, tickers: "BBB" }, benchmark: { reason: "Sin comparación." }, mxn: null,
  };
  await page.route("**/api/v1/portfolio/history", (route) => route.fulfill({ json: { available: true, currency: "USD", documented, reports: [] } }));
  await page.goto("/informe");
  await expect(page.getByText(/Incluye 1 operación de AAA de tus PDF que todavía no está en tu libro\. Estas cifras no cuentan 2 operaciones de BBB/)).toBeVisible();
});

test("informe: lo metido, la ganancia total y el resultado por año", async ({ page }) => {
  const found = {
    totals: { total: "250.00" }, rows: [], unpriced: [], price_at: null,
    money: { invested: "1000.00", unrecorded: "40.00", gain_pct: "25.00", reason: null, to: "2026-06-03", recorded_mxn: null },
  };
  await page.route("**/api/v1/portfolio/results", (route) => route.fulfill({ json: { by_currency: { USD: found } } }));
  const year = (y, gain, twr) => ({ year: y, gain, twr_pct: twr, index_pct: "4.00", months: [] });
  const documented = {
    from: "2025-06-01", to: "2026-06-03", gain: "10.00", income: "0.00", money_pct: null, twr_pct: "1.00", annualized: false, reason: null,
    benchmark: { reason: null, ticker: "VOO", gain: "5.00", money_pct: null }, mxn: null, monthly: { years: [year(2025, "30.00", "3.00"), year(2026, "-20.00", null)] },
  };
  await page.route("**/api/v1/portfolio/history", (route) => route.fulfill({ json: { available: true, currency: "USD", documented, reports: [] } }));
  await page.goto("/informe");
  await expect(page.getByText("≈ $1,000.00 USD")).toBeVisible();
  await expect(page.getByText("+$250.00", { exact: true })).toBeVisible();
  await expect(page.getByText(/\+25\.00\s?% de lo metido; ventas, dividendos y lo no vendido/)).toBeVisible();
  await expect(page.getByRole("table", { name: "Resultado por año" }).getByRole("row", { name: /^2026.*20\.00/ })).toContainText("—");
  await page.unroute("**/api/v1/portfolio/results");
  await page.route("**/api/v1/portfolio/results", (route) => route.fulfill({ status: 500, json: { detail: "Falla de prueba." } }));
  await page.reload();
  await expect(page.getByText("Lo que has metido y tu ganancia total")).toBeVisible();
  await expect(page.getByRole("table", { name: "Posiciones" })).toBeVisible();
});
