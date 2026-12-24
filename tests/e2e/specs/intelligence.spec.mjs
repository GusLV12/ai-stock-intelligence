import { expect, test } from "@playwright/test";
import { watchErrors } from "./helpers.mjs";

test("guía, exposición y secciones con teclado y movimiento reducido", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/inteligencia");
  await expect(page.getByRole("heading", { name: "¿Para qué sirve esta vista?" })).toBeVisible();
  await expect(page.getByText("Los escenarios son hipotéticos", { exact: false })).toBeVisible();
  const exposure = page.getByRole("tab", { name: "Exposición" });
  await expect(exposure).toHaveAttribute("aria-selected", "true");
  await expect(page.getByRole("table", { name: "Por emisora" })).toBeVisible();
  await expect(page.getByRole("table", { name: "Por clase de activo" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "¿Para qué sirve la política?" })).toBeVisible();
  await expect(page.getByText("Los porcentajes que dejes vacíos", { exact: false })).toBeVisible();
  await page.getByText("Fuentes y antigüedad de los datos").click();
  await expect(page.getByText("Efectivo reportado")).toBeVisible();
  await page.getByLabel("Máximo por clase").fill("ETF:");
  await page.getByRole("button", { name: "Guardar política" }).click();
  await expect(page.getByText("Usa pares únicos", { exact: false })).toBeVisible();
  await exposure.focus();
  await page.keyboard.press("ArrowRight");
  await expect(page.getByRole("tab", { name: "Rebalanceo" })).toBeFocused();
  await expect(page.getByRole("button", { name: "Calcular propuesta" })).toBeVisible();
  await page.getByLabel("Objetivos (%)").fill("AAA:40, BBB:");
  await page.getByRole("button", { name: "Calcular propuesta" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "Usa pares únicos" })).toBeVisible();
  await page.getByRole("tab", { name: "Rebalanceo" }).focus();
  await page.keyboard.press("ArrowRight");
  await expect(page.getByRole("tab", { name: "Escenarios" })).toHaveAttribute("aria-selected", "true");
  await page.getByRole("tab", { name: "Riesgo histórico" }).click();
  await expect(page.getByLabel("Ventana (días)")).toBeVisible();
  await page.getByRole("tab", { name: "Tesis" }).click();
  await expect(page.getByRole("button", { name: "Guardar tesis" })).toBeVisible();
});

test("un shock a medias se avisa y la tesis se guarda con su emisora y en español", async ({ page }) => {
  await page.goto("/inteligencia");
  await page.getByRole("tab", { name: "Escenarios" }).click();
  await page.getByLabel("USD/MXN (%)").fill("5");
  await page.getByLabel("Shock propio: objetivo").fill("AAA");
  await page.getByRole("button", { name: "Simular" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "indica el objetivo y su variación" })).toBeVisible();

  await page.getByRole("tab", { name: "Tesis" }).click();
  await page.getByLabel("Título").fill("Tesis e2e");
  await page.getByLabel("Emisora (opcional)").selectOption({ label: await page.getByLabel("Emisora (opcional)").locator("option").nth(1).innerText() });
  await page.getByLabel("Tesis", { exact: true }).last().fill("Porque sí");
  await page.getByLabel("Riesgos").fill("Alguno");
  await page.getByLabel("Qué la invalidaría").fill("Algo");
  await page.getByRole("button", { name: "Guardar tesis" }).click();
  await expect(page.getByRole("row", { name: /Tesis e2e Abierta Largo plazo 0/ })).toBeVisible();
  await page.getByRole("row", { name: /Tesis e2e/ }).getByRole("button", { name: "Abrir" }).click();
  await page.getByPlaceholder("Seguimiento").fill("Sigue igual");
  await page.getByPlaceholder("Seguimiento").press("Enter");
  await expect(page.getByText("Abierta: Sigue igual")).toBeVisible();
});

test("la composición de un fondo se carga y se suma a lo que se tiene directamente", async ({ page }) => {
  // La base ficticia no tiene fondos: se simula la respuesta para ver la sección y el envío del archivo.
  const fund = { ticker: "FND", instrument_id: 9, weight: "0.200000", loaded: false };
  let saved = false;
  await page.route("**/api/v1/portfolio/exposure", async (route) => {
    const data = await (await route.fetch()).json();
    data.etf_look_through = saved
      ? { available: true, note: null, etf_positions: ["FND"], overlap: ["AAA"], overlap_weight: "0.021000", unidentified: "0.049000", company_count: 1,
          funds: [{ ...fund, loaded: true, as_of: "2026-11-30", age_days: 22, stale: false, filename: "fondo.csv", companies: 3, identified: "0.755000" }],
          companies: [{ ticker: "AAA", name: "Alfa Inc", direct: "0.600000", indirect: "0.021000", total: "0.621000", funds: ["FND"] }] }
      : { available: false, note: "Los fondos se muestran sin desglosar.", etf_positions: ["FND"], funds: [fund] };
    await route.fulfill({ json: data });
  });
  await page.route("**/api/v1/portfolio/fund-compositions", async (route) => {
    expect(route.request().headers()["x-csrftoken"]).toBeTruthy();
    saved = true;
    await route.fulfill({ status: 201, json: { id: 1, created: true, companies: 3, total_weight: "0.79" } });
  });
  await page.goto("/inteligencia");
  await page.getByText("Cargar la composición de un fondo").click();
  await page.getByLabel("Fecha de los datos").fill("2026-11-30");
  await page.getByLabel("Archivo (CSV o Excel)").setInputFiles({ name: "fondo.csv", mimeType: "text/csv", buffer: Buffer.from("Ticker,Weight (%)\nAAA,10.5\n") });
  await page.getByRole("button", { name: "Cargar composición" }).click();
  await expect(page.getByText("Composición guardada: 3 empresas.")).toBeVisible();
  await expect(page.getByRole("row", { name: /AAA/ }).filter({ hasText: "62.10%" })).toBeVisible();
  await expect(page.getByText("tus fondos añaden 2.10% a esas posiciones", { exact: false })).toBeVisible();
  // En el celular las cifras caben junto al nombre, sin desplazar la tabla de lado.
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(page.getByText("60.00% directo")).toBeVisible();
  await expect(page.getByText("2.10% en fondos")).toBeVisible();
  const table = page.getByRole("region", { name: /^Empresas directas/ });
  expect(await table.evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(0);
});

test("simular una compra muestra el antes y el después sin registrar nada", async ({ page }) => {
  const errors = watchErrors(page);
  await page.goto("/inteligencia");
  await expect(page.getByRole("table", { name: "Por emisora" })).toBeVisible();
  const names = await page.getByRole("table", { name: "Por emisora" }).getByRole("rowheader").allTextContents();
  const ticker = names.find((n) => n !== "Efectivo");
  await page.getByRole("tab", { name: "Simular operación" }).click();
  await page.getByLabel("Emisora", { exact: true }).fill(ticker);
  await page.getByLabel("Cantidad").fill("100");
  await page.getByLabel("Se paga").selectOption({ label: "Con una aportación nueva" });
  await page.getByRole("button", { name: "Simular" }).click();
  const table = page.getByRole("table", { name: "Cartera antes y después de la operación" });
  await expect(table.getByRole("rowheader", { name: `Peso de ${ticker}` })).toBeVisible();
  await expect(page.getByText(/No registra ni envía operaciones/)).toBeVisible();
  for (const width of [390, 1280]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
    expect(await table.evaluate((el) => el.parentElement.scrollWidth - el.parentElement.clientWidth)).toBeLessThanOrEqual(0);
    if (process.env.VER) await page.screenshot({ path: `${process.env.VER}/imp${width}.png`, fullPage: true });
  }
  await page.getByRole("combobox", { name: "Operación" }).selectOption("sell");
  await page.getByLabel("Cantidad").fill("99999999");
  await page.getByRole("button", { name: "Simular" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "Solo tienes" })).toBeVisible();
  expect(errors.filter((e) => !/400/.test(e))).toEqual([]);
});

test("riesgo: beta y pérdida en un día malo, en dinero y con sus límites", async ({ page }) => {
  const losses = { var_95: "0.021247", expected_shortfall_95: "0.032153", tail_days: 13, var_95_usd: "212.47", expected_shortfall_95_usd: "321.53", worst_day: { date: "2026-03-10", return: "-0.060447" } };
  const asset = { observations: 250, from: "2025-12-26", to: "2026-12-23", annualized_volatility: "0.31", max_drawdown: "-0.2", return_over_window: "0.1" };
  const reply = (portfolio, index) => ({ evaluable: true, window: { from: "2025-12-26", to: "2026-12-23" }, index, assets: { AAA: { ...asset, beta: "1.348907" }, BBB: { ...asset, beta: null } }, correlation_matrix: { AAA: { AAA: "1" } }, average_pairwise_correlation: null, warnings: [], disclaimer: "Métricas históricas.", provenance: [], fx: null,
    portfolio: { annualized_volatility: "0.23", observations: 250, from: "2025-12-26", to: "2026-12-23", covered_share_of_invested: "1", diversification_benefit: "0.2", ...portfolio } });
  let body = reply({ beta: "1.348907", daily_losses: losses }, "VOO");
  await page.route("**/api/v1/portfolio/risk*", (route) => route.fulfill({ json: body }));
  await page.goto("/inteligencia");
  await page.getByRole("tab", { name: "Riesgo histórico" }).click();
  const stat = (label) => page.locator(".stat").filter({ hasText: label });
  await expect(stat("Sensibilidad al mercado (beta)")).toContainText("1.35");
  await expect(stat("Un día malo (VaR 95%)")).toContainText("212.47");
  await expect(stat("Un día malo (VaR 95%)")).toContainText("1 de cada 20 días");
  await expect(stat("Promedio de los peores días")).toContainText("321.53");
  await expect(stat("Peor día")).toContainText("-6.0%");
  await expect(stat("Peor día")).toContainText("10 mar 2026"); // el día de la bolsa, sin correrlo por la zona horaria
  await expect(page.getByText(/Una pérdida futura puede ser mayor/)).toBeVisible();
  for (const width of [390, 1280]) {
    await page.setViewportSize({ width, height: 900 });
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
    if (process.env.VER) await page.screenshot({ path: `${process.env.VER}/rie${width}.png`, fullPage: true });
  }
  body = reply({ beta: null, daily_losses: null }, null); // sin índice ni días suficientes
  await page.getByRole("button", { name: "Recalcular" }).click();
  await expect(stat("Sensibilidad al mercado (beta)")).toContainText("no evaluable");
  await expect(stat("Un día malo")).toHaveCount(0);
});
