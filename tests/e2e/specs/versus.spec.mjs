import { expect, test } from "@playwright/test";
import { watchErrors } from "./helpers.mjs";

const PATH = "**/api/v1/portfolio/versus-index";
const side = (count, beat, median) => ({ count, beat, beat_pct: count ? String(Math.round(beat / count * 100)) : null, median_points: median, difference: null });
const horizon = (months, waiting, main) => ({ months, waiting, ...main, kinds: { first: side(30, 18, `${months}.10`), below: side(8, 6, "9.99"), above: side(0, 0, null) } });
const blend = [[0, "12.00", "-18.00"], [30, "11.00", "-16.00"], [50, "10.00", "-15.00"], [100, "8.00", "-11.00"]].map(([index_share, twr_pct, worst_fall_pct]) => ({ index_share, twr_pct, worst_fall_pct }));
const measured = (extra) => ({ from: "2025-11-26", to: "2026-11-25", days: 251, beta: "1.20", own_pct: "12.00", index_pct: "8.00", same_risk_pct: "9.60", extra_points: "2.40", annual_low_pct: "-21.00", annual_high_pct: "27.00", clear: false, blend, ...extra });
const DATA = {
  available: true, currency: "USD", reason: null, fund: { ticker: "VOO", as_of: "2026-12-28", reason: null },
  totals: { total: "1200.00", index: "700.00", versus: "500.00" }, years_reason: null,
  years: [{ year: 2025, missing: [], own: "600.00", index: "380.00", versus: "220.00" }, { year: 2026, missing: [], own: "600.00", index: "320.00", versus: "280.00" }],
  rows: [["AAA", "700.00", "-20.00", true], ["BBB", "-200.00", "300.00", false]].map(([ticker, versus, year, held]) => ({ ticker, versus, year, held, estimated: ticker === "BBB" })),
  decisions: { reason: null, fund: "VOO", as_of: "2026-12-28", count: 1, unknown: [], horizons: [horizon(1, 0, side(38, 19, "-0.50")), horizon(3, 4, side(34, 20, "3.40")), horizon(6, 38, side(0, 0, null))],
    rows: [{ ticker: "AAA", date: "2026-10-01", amount: "100.00", kind: "first", ahead: { 1: "5.00", 3: null, 6: null }, waiting: [3, 6] }] },
  adjusted: { year: measured(), all: measured({ beta: "0.96", clear: true, annual_low_pct: "1.00" }) },
  blend: [[0, "1200.00", "0.00"], [30, "1050.00", "-150.00"], [50, "950.00", "-250.00"], [100, "700.00", "-500.00"]].map(([index_share, gain, extra]) => ({ index_share, gain, extra })),
};

test("la pantalla abre desde el menú y dice lo que falta con los datos de la base", async ({ page }) => {
  const errors = watchErrors(page);
  await page.goto("/calculadoras");
  await page.getByRole("link", { name: "Yo contra el S&P 500" }).click();
  await expect(page).toHaveURL(/\/indice$/, { timeout: 30_000 });
  await expect(page.getByRole("heading", { name: "Yo contra el S&P 500", level: 1 })).toBeVisible();
  await expect(page.getByRole("region", { name: "Tu ventaja" })).toContainText("faltan cierres de VOO", { timeout: 20_000 });
  await expect(page.getByRole("region", { name: "Tus compras contra el índice" })).toContainText("No se puede evaluar");
  expect(errors).toEqual([]);
});

test("ventaja, quién la explica, compras por plazo y mismo riesgo", async ({ page }) => {
  const errors = watchErrors(page);
  await page.route(PATH, (route) => route.fulfill({ json: DATA }));
  await page.goto("/indice");
  const ahead = page.getByRole("region", { name: "Tu ventaja" });
  await expect(ahead).toContainText("+$500.00");
  await expect(ahead).toContainText("Los dos se miden al cierre del 28 dic 2026");
  await expect(ahead.getByRole("row").nth(1)).toContainText("2026"); // el más reciente primero

  const who = page.getByRole("region", { name: "Quién suma y quién resta" });
  await expect(who.getByRole("listitem").first()).toContainText("AAA");
  await who.getByRole("button", { name: "En 2026" }).click();
  await expect(who.getByRole("listitem").first()).toContainText("BBB");
  await expect(who).toContainText("Con compras estimadas");

  const buys = page.getByRole("region", { name: "Tus compras contra el índice" });
  const kinds = buys.getByRole("table", { name: /tipo de compra después de 3 meses/ });
  await expect(kinds.getByRole("row", { name: /por debajo/ })).toContainText("Son pocas");
  await expect(kinds.getByRole("row", { name: /Primera/i })).toContainText("+3.10");
  await buys.getByRole("button", { name: "1 mes" }).click();
  await expect(buys.getByRole("table", { name: /después de 1 mes/ }).getByRole("row", { name: /Primera/i })).toContainText("+1.10");
  await buys.getByText("Ver cada compra").click();
  const cells = buys.getByRole("row", { name: /AAA/ }).getByRole("cell");
  await expect(cells).toHaveText([/^\+5\.00/, "Aún no", "Aún no"]);

  const risk = page.getByRole("region", { name: "Con el mismo movimiento de mercado" });
  await expect(risk.getByRole("note")).toContainText("no se distingue de la suerte");
  await expect(risk).toContainText("se movió en promedio 1.20%");
  await expect(risk).toContainText("+2.40");
  await expect(risk.getByRole("row", { name: /^30%/ })).toContainText("−16.00%");
  await risk.getByRole("button", { name: "Todo" }).click();
  await expect(risk).toContainText("se movió en promedio 0.96%");
  await expect(risk.getByRole("note")).toContainText("No asegura que se repita");
  await expect(page.getByRole("region", { name: "Una parte de cada compra en el índice" })).toContainText("−$150.00 frente a lo que hiciste");
  expect(errors).toEqual([]);
});

test("al empezar el año, sin nada que comparar en él, se ve lo de siempre", async ({ page }) => {
  await page.route(PATH, (route) => route.fulfill({ json: { ...DATA, rows: DATA.rows.map((r) => ({ ...r, year: r.held ? "0.00" : null })) } }));
  await page.goto("/indice");
  const who = page.getByRole("region", { name: "Quién suma y quién resta" });
  await expect(who.getByRole("listitem").first()).toContainText("AAA");
  await expect(who.getByRole("button", { name: "En 2026" })).toHaveCount(0);
});

test("dice por qué falta un año o la medida del mismo riesgo", async ({ page }) => {
  const years = [{ year: 2026, missing: ["AAA"], own: null, index: null, versus: null }];
  await page.route(PATH, (route) => route.fulfill({ json: { ...DATA, years, adjusted: null, adjusted_reason: "Disponible con una sola cuenta de GBM Trading USA." } }));
  await page.goto("/indice");
  await expect(page.getByRole("region", { name: "Con el mismo movimiento de mercado" })).toContainText("No se puede evaluar. Disponible con una sola cuenta de GBM Trading USA.");
  await expect(page.getByRole("region", { name: "Tu ventaja" })).toContainText("AAA");
});

test("cabe en el celular y avisa si falla", async ({ page }) => {
  await page.route(PATH, (route) => route.fulfill({ json: DATA }));
  for (const width of [320, 375]) {
    await page.setViewportSize({ width, height: 800 });
    await page.goto("/indice");
    await page.getByText("Ver cada compra").click();
    await page.getByText("Ver cada emisora").click();
    // ninguna tabla esconde sus cifras tras un desplazamiento
    await expect.poll(() => page.locator(".tablewrap").evaluateAll((all) => all.filter((e) => e.scrollWidth > e.clientWidth + 1).map((e) => `${e.querySelector("caption").textContent}: ${e.scrollWidth} de ${e.clientWidth}`))).toEqual([]);
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBe(0);
  }
  await page.unroute(PATH);
  await page.route(PATH, (route) => route.fulfill({ status: 500, json: { detail: "Fallo de prueba." } }));
  await page.reload();
  await expect(page.locator("main").getByRole("alert")).toBeVisible();
});
