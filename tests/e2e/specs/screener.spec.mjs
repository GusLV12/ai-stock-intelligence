import { expect, test } from "@playwright/test";
import { login, watchErrors } from "./helpers.mjs";

test("Screener: lee estados con origen SEC, calcula el F-Score y declara la fuente y los límites", async ({ page }) => {
  const errors = watchErrors(page);
  await login(page);
  await page.goto("/screener");
  await expect(page.getByRole("heading", { name: "Screener", exact: true })).toBeVisible();
  await expect(page.getByText(/se traen solos de Yahoo/)).toBeVisible();
  await expect(page.getByLabel(/Datos hasta la fecha/)).toHaveAttribute("type", "date");

  await expect(page.getByText("No se muestran resultados de ejemplo.", { exact: false })).toBeVisible();
  await page.getByRole("button", { name: "Ejecutar y guardar" }).click();
  const fila = page.getByRole("row", { name: /^AAA Aprobada/ });
  await expect(fila).toBeVisible();
  await expect(page.getByText("No se muestran resultados de ejemplo.", { exact: false })).toHaveCount(0);
  await expect(fila).toContainText("FY2024 v1 · SEC");
  await page.getByLabel("Mostrar también las no aprobadas").check();
  const primeras = () => page.getByRole("table", { name: "Resultados del screener" }).getByRole("rowheader").allTextContents();
  const alfabetico = await primeras();
  expect(alfabetico).toEqual([...alfabetico].sort());
  await page.getByLabel("Ordenar por").selectOption({ label: "F-Score, mayor primero" });
  expect((await primeras())[0]).toBe("AAA"); // la única con estados
  await expect(fila).toContainText("Parcial"); // estados de 2024 frente a la fecha actual: desactualizados (> 15 meses)
  await expect(page.getByText("Empresas que cumplen tus filtros, para investigarlas.")).toBeVisible();
  expect(errors).toEqual([]);
});

test("Screener en móvil conserva filtros, exportación y acceso por teclado", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/screener");
  await expect(page.getByRole("heading", { name: "Resultados del screener" })).toBeVisible();
  const file = page.locator('input[type="file"]');
  await file.focus();
  await expect(file).toBeFocused();
  await page.getByLabel("F-Score mínimo (0–9)").fill("7");
  await page.getByRole("button", { name: "Ejecutar y guardar" }).click();
  await expect(page.getByRole("region", { name: "Resultados" })).toBeVisible();
  await page.getByLabel("Mostrar también las no aprobadas").check();
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Exportar CSV" }).click();
  expect((await download).suggestedFilename()).toMatch(/^screener-\d+\.csv$/);
  const excel = page.waitForEvent("download");
  await page.getByRole("button", { name: "Exportar Excel" }).click();
  expect((await excel).suggestedFilename()).toMatch(/^screener-\d+\.xlsx$/);
  const template = page.waitForEvent("download");
  await page.getByRole("button", { name: "Plantilla Excel" }).click();
  expect((await template).suggestedFilename()).toBe("plantilla-estados-financieros.xlsx");
});

test("filtros de precio, tamaño y negocio, y su versión guardada", async ({ page }) => {
  const errors = watchErrors(page);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/screener");
  await page.getByLabel("País de la sede").selectOption("Estados Unidos");
  await page.getByLabel(/P\/E máximo/).fill("50");
  await page.getByLabel(/Valor de mercado mínimo/).fill("2.5");
  await page.getByLabel(/utilidad por acción mínimo/).fill("40");
  const sent = page.waitForRequest((r) => r.url().endsWith("/screeners/fair-value") && r.method() === "POST");
  await page.getByRole("button", { name: "Ejecutar y guardar" }).click();
  expect((await sent).postDataJSON()).toEqual({ max_pe: "50", min_eps_growth: "0.40", min_market_cap: "2500000000", country: "Estados Unidos" });
  await expect(page.getByRole("region", { name: "Resultados" })).toBeInViewport();
  await page.getByLabel("Mostrar también las no aprobadas").check();
  const row = page.getByRole("row", { name: /^AAA No aprobada/ }); // P/E sobre 50; la app no conoce su país
  await expect(row).toContainText("P/E máximo");
  await expect(row).toContainText("Sin dato: País");
  await expect(row).toContainText(/P\/E \d+/);

  await page.getByLabel(/Nombre para guardar estos filtros/).fill("Grandes y baratas");
  await page.getByRole("button", { name: "Guardar filtros" }).click();
  await page.reload();
  await expect(page.getByLabel("País de la sede").locator("option")).not.toHaveCount(1);
  await page.getByRole("button", { name: /^Grandes y baratas/ }).click();
  await expect(page.getByLabel("País de la sede")).toHaveValue("Estados Unidos");
  await expect(page.getByLabel(/Valor de mercado mínimo/)).toHaveValue("2.5");
  await expect(page.getByLabel(/utilidad por acción mínimo/)).toHaveValue("40");
  for (const width of [320, 390, 1280]) {
    await page.setViewportSize({ width, height: 900 });
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
    if (process.env.VER) await page.screenshot({ path: `${process.env.VER}/filtros${width}.png`, fullPage: true });
  }
  await page.getByRole("button", { name: /^Borrar Grandes/ }).click();
  await expect(page.getByText(/se borró/)).toBeVisible();
  expect(errors).toEqual([]);
});

test("un F-Score mínimo mal escrito se avisa y no se ignora", async ({ page }) => {
  await login(page);
  await page.goto("/screener");
  const field = page.getByLabel("F-Score mínimo (0–9)");
  for (const value of ["7.5", "siete"]) {
    await field.fill(value);
    await page.getByRole("button", { name: "Ejecutar y guardar" }).click();
    await expect(page.locator(".screener-main").getByRole("alert")).toHaveText("El F-Score mínimo debe ser un número entero de 0 a 9.");
  }
  await expect(page.getByRole("heading", { name: "Resultados del screener" })).toHaveCount(0);
});

test("guardar, recuperar, reemplazar y borrar filtros del screener", async ({ page }) => {
  const errors = watchErrors(page);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/screener");
  const name = page.getByLabel(/Nombre para guardar estos filtros/);
  const margin = page.getByLabel(/Margen de seguridad mínimo/);
  const fcf = page.getByLabel("Exigir flujo de caja libre positivo");
  await expect(page.getByRole("button", { name: "Guardar filtros" })).toBeDisabled();
  await margin.fill("7");
  await fcf.check();
  await name.fill("Calidad con un margen de seguridad razonable para revisar");
  await name.press("Enter"); // guarda, no ejecuta
  await expect(page.getByText(/se guardó/)).toBeVisible();
  await expect(page.getByRole("region", { name: "Resultados" })).toHaveCount(0);

  await page.reload();
  const saved = page.getByRole("button", { name: /^Calidad con un margen/ });
  await saved.click();
  await expect(margin).toHaveValue("7");
  await expect(fcf).toBeChecked();
  expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
  if (process.env.VER) await page.screenshot({ path: `${process.env.VER}/scr390.png`, fullPage: true });

  await margin.fill("12.5");
  await name.fill("CALIDAD con un margen de seguridad razonable para revisar");
  await page.getByRole("button", { name: "Guardar filtros" }).click();
  await expect(page.getByText(/se actualizó/)).toBeVisible();
  await page.setViewportSize({ width: 1280, height: 900 });
  if (process.env.VER) await page.screenshot({ path: `${process.env.VER}/scr1280.png` });
  await page.getByRole("button", { name: /^Borrar CALIDAD/ }).click();
  await expect(page.getByText(/se borró/)).toBeVisible();
  await expect(page.getByRole("button", { name: /^Borrar/ })).toHaveCount(0);
  expect(errors).toEqual([]);
});
