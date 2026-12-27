import { readFile } from "node:fs/promises";
import { expect, test } from "@playwright/test";
import { watchErrors } from "./helpers.mjs";

test("se comparan casos y se exportan con sus supuestos", async ({ page }) => {
  const errors = watchErrors(page);
  await page.goto("/calculadoras");
  const calculate = async (final) => {
    await page.getByLabel("Valor inicial").fill("100");
    await page.getByLabel("Valor final").fill(final);
    await page.getByLabel("Años").fill("2");
    await page.getByRole("button", { name: "Calcular" }).click();
    await page.getByRole("button", { name: "Agregar a la comparación" }).click();
  };
  await calculate("121");
  await calculate("144");
  const panel = page.getByRole("region", { name: "Comparación de casos" });
  await expect(panel.getByRole("row", { name: /Caso 1.*CAGR \(%\): 10\b/ })).toBeVisible();
  await expect(panel.getByRole("row", { name: /Caso 2.*Valor final: 144.*CAGR \(%\): 20\b/ })).toBeVisible();
  const download = page.waitForEvent("download");
  await panel.getByRole("button", { name: "Exportar comparación (CSV)" }).click();
  const csv = await readFile(await (await download).path(), "utf8");
  expect(csv).toContain('"Caso","Calculadora","Valor inicial","Valor final","Años","CAGR (%)","Retorno total (%)"');
  expect(csv).toContain('"Caso 2","CAGR histórico","100","144","2","20","44"');
  await panel.getByRole("button", { name: "Quitar Caso 1" }).click();
  await expect(panel.getByRole("row", { name: /Caso 1/ })).toHaveCount(0);
  expect(errors).toEqual([]);
});

test("la coma de miles no cambia la cifra y la coma decimal se entiende", async ({ page }) => {
  await page.goto("/calculadoras");
  await page.getByLabel("Valor inicial").fill("100");
  await page.getByLabel("Valor final").fill("10,000");
  await page.getByLabel("Años").fill("2");
  const sent = page.waitForRequest((r) => r.url().endsWith("/calculators/cagr") && r.method() === "POST");
  await page.getByRole("button", { name: "Calcular" }).click();
  expect((await sent).postDataJSON()).toMatchObject({ initial: "100", final: "10000", years: "2" });
  await expect(page.getByRole("region", { name: "Resultado" })).toContainText("900.00%");
  await page.getByLabel("Años").fill("2,5");
  const again = page.waitForRequest((r) => r.url().endsWith("/calculators/cagr") && r.method() === "POST");
  await page.getByRole("button", { name: "Calcular" }).click();
  expect((await again).postDataJSON().years).toBe("2.5");
});

test("la proyección parte de los datos de una emisora y los supuestos los pone el usuario", async ({ page }) => {
  const errors = watchErrors(page);
  const issuer = (id, value) => ({ id, name: `Ficticia ${value}`, identifiers: [{ kind: "TICKER", value }] });
  await page.route("**/api/v1/instruments", (route) => route.fulfill({ json: [issuer(7, "AAA"), issuer(8, "FND")] }));
  await page.route("**/api/v1/fundamentals/8/fair-value-inputs", (route) => route.fulfill({ json: { reason: "Sin estados financieros cargados." } }));
  await page.route("**/api/v1/fundamentals/7/fair-value-inputs", (route) => route.fulfill({ json: {
    reason: null, fiscal_year: 2025, period_end: "2025-12-31", source: "YAHOO_UNOFFICIAL", currency: "USD", notes: [], dividend_12m: "1.5000",
    price: { value: "100", date: "2026-01-05", provider: "YAHOO_UNOFFICIAL" }, metrics: { pe: "5.0000", p_b: null, p_s: "20.0000", p_fcf: null },
    peers: [{ ticker: "B", pe: "10" }, { ticker: "C", pe: "30" }, { ticker: "D", pe: "18", p_s: "4" }],
    revenue_growth: { pct: "8.0", from: 2022, to: 2025 }, net_income_growth: { pct: "12.0", from: 2022, to: 2025 }, fcf_growth: null,
  } }));
  await page.goto("/calculadoras?ticker=aaa");
  const box = page.getByRole("group", { name: "Datos de una emisora" });
  await expect(box.getByText(/AAA vale .*100\.00.* y su P\/E es 20/)).toBeVisible();
  await expect(box.getByText(/Mediana de 3 parecidas: P\/E de 18/)).toBeVisible();
  await expect(box.getByText(/Cambio de la utilidad de la empresa entre 2022 y 2025: 12\.0% por año/)).toBeVisible();
  const field = (name) => page.locator(`form [name=${name}]`);
  await expect(field("buy_price")).toHaveValue("100");
  await expect(field("fundamental_initial")).toHaveValue("5.0000");
  for (const name of ["growth", "years", "exit_multiple"]) await expect(field(name)).toHaveValue(""); // los supuestos no se proponen
  await field("growth").fill("10");
  await field("years").fill("2");
  await field("exit_multiple").fill("20");
  await page.getByRole("button", { name: "Calcular" }).click();
  await expect(page.getByRole("region", { name: "Resultado" })).toContainText("10.00%");
  await box.getByLabel("Partir de").selectOption("p_s");
  await expect(field("fundamental_initial")).toHaveValue("20.0000");
  await expect(field("growth")).toHaveValue("10");
  await expect(field("exit_multiple")).toHaveValue(""); // un P/E no sirve para ventas
  await expect(page.getByRole("region", { name: "Resultado" })).toHaveCount(0); // el resultado era de otra base
  await expect(box.getByText(/Mediana/)).toHaveCount(0); // solo una parecida con P/S
  for (const width of [320, 390, 1280]) {
    await page.setViewportSize({ width, height: 900 });
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
    if (process.env.VER) await page.screenshot({ path: `${process.env.VER}/calc${width}.png`, fullPage: true });
  }
  await box.getByLabel("Traer los datos de una emisora").fill("fnd");
  await box.getByRole("button", { name: "Traer datos" }).click();
  await expect(box.getByRole("status")).toHaveText("FND: Sin estados financieros cargados.");
  await box.getByLabel("Traer los datos de una emisora").fill("zzz");
  await box.getByRole("button", { name: "Traer datos" }).click();
  await expect(box.getByRole("status")).toHaveText("No encontré ZZZ en tu catálogo.");
  expect(errors).toEqual([]);
});

test("el rendimiento en pesos y tras la inflación", async ({ page }) => {
  const errors = watchErrors(page);
  await page.goto("/calculadoras");
  const result = page.getByRole("region", { name: "Resultado" });
  await page.getByRole("tab", { name: "Rendimiento en pesos" }).click();
  await page.getByLabel("Rendimiento en dólares (%)").fill("10");
  await page.getByLabel("Pesos por dólar al comprar").fill("20");
  await page.getByLabel("Pesos por dólar al final").fill("18");
  await page.getByRole("button", { name: "Calcular" }).click();
  await expect(result).toContainText("-1.00%"); // 1.10 × 0.90 − 1
  await expect(result).toContainText("-10.00%");
  await page.getByRole("button", { name: "Agregar a la comparación" }).click();
  await expect(page.getByRole("region", { name: "Comparación de casos" })).toContainText("Rendimiento en pesos (%): -1");
  await page.getByRole("tab", { name: "Tras la inflación" }).click();
  await page.getByLabel("Rendimiento (%)", { exact: true }).fill("10");
  await page.getByLabel("Inflación (%)", { exact: true }).fill("4");
  await page.getByRole("button", { name: "Calcular" }).click();
  await expect(result).toContainText("5.77%");
  expect(errors).toEqual([]);
});
