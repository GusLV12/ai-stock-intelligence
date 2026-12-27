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
  await expect(page.getByRole("tab", { name: "Aportar y rebalancear" })).toBeFocused();
  await expect(page.getByRole("button", { name: "Calcular propuesta" })).toBeVisible();
  await page.getByLabel("Objetivos (%)").fill("AAA:40, BBB:");
  await page.getByRole("button", { name: "Calcular propuesta" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "Usa pares únicos" })).toBeVisible();
  await page.getByRole("tab", { name: "Aportar y rebalancear" }).focus();
  await page.keyboard.press("ArrowRight");
  await expect(page.getByRole("tab", { name: "Escenarios" })).toHaveAttribute("aria-selected", "true");
  await page.getByRole("tab", { name: "Riesgo histórico" }).click();
  await expect(page.getByLabel("Ventana (días)")).toBeVisible();
  await page.getByRole("tab", { name: "Tesis" }).click();
  await expect(page.getByRole("button", { name: "Guardar tesis" })).toBeVisible();
});

test("perfil de la cartera por país, tamaño, valor, crecimiento e impulso", async ({ page }) => {
  const errors = watchErrors(page);
  await page.goto("/inteligencia");
  await page.route("**/api/v1/portfolio/profile", async (route) => { // la base de pruebas no tiene deuda ni efectivo
    const response = await route.fetch();
    const data = await response.json();
    const solid = { ...data.rows[0], operating_margin: "0.1234", roic: "0.456", current_ratio: "1.3", bank: false, debt_uncovered: false };
    data.rows = [...data.rows, { ...solid, ticker: "DEBE", debt_years: "3.14" }, { ...solid, ticker: "LIBRE", debt_years: "0" }, { ...solid, ticker: "SINGAN", debt_years: null, debt_uncovered: true }, { ...solid, ticker: "BANCO", operating_margin: null, roic: null, current_ratio: null, debt_years: null, bank: true }];
    await route.fulfill({ response, json: data });
  });
  await page.getByRole("tab", { name: "Perfil" }).click();
  await expect(page.getByRole("heading", { name: "Perfil de tu cartera" })).toBeVisible();
  await expect(page.getByRole("table", { name: "Por país" })).toBeVisible();
  await expect(page.getByRole("table", { name: "Por tamaño" })).toBeVisible();
  const table = page.getByRole("table", { name: "Valor, crecimiento e impulso de cada empresa" });
  await expect(table.getByRole("row").filter({ hasText: "AAA" })).toContainText("+20.0%"); // 1,000 → 1,200 de ingresos
  const solid = page.getByRole("table", { name: "Margen, ROIC, deuda y pagos a un año de cada empresa" });
  await expect(solid.getByRole("row").filter({ hasText: "BANCO" })).toContainText("banco");
  await expect(page.getByText("1 de 3 tienen más efectivo que deuda. La que más debe para lo que gana es DEBE: 3.1 años de lo que genera al operar. SINGAN debe y no genera ganancia al operar.")).toBeVisible();
  await expect(page.getByText("no predice lo que harán").or(page.getByText("solo cubre el")).first()).toBeVisible();
  for (const width of [320, 390, 1280]) {
    await page.setViewportSize({ width, height: 900 });
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
    for (const box of await page.locator(".intel-panel .tablewrap").all()) expect(await box.evaluate((e) => e.scrollWidth - e.clientWidth), `tabla a ${width} px`).toBeLessThanOrEqual(0);
    if (process.env.VER) await page.locator(".intel-panel").screenshot({ path: `${process.env.VER}/perfil${width}.png` });
  }
  expect(errors).toEqual([]);
});

test("rango posible: abanico, prueba con el pasado y opciones", async ({ page }) => {
  const errors = watchErrors(page);
  await page.goto("/inteligencia");
  await page.getByRole("tab", { name: "Rango posible" }).click();
  await expect(page.getByText("No se puede calcular")).toBeVisible(); // la base ficticia no tiene un año de cierres
  const money = (v) => v.toFixed(6);
  await page.route("**/api/v1/portfolio/outlook?*", (route) => {
    const q = new URL(route.request().url()).searchParams;
    const months = Number(q.get("months"));
    route.fulfill({ json: {
      evaluable: true, reason: null, months, years: Number(q.get("years")), annual_pct: q.get("annual_pct"), value_usd: money(1e6), note: "Es un escenario, no una predicción.",
      path: Array.from({ length: months + 1 }, (_, i) => ({ month: i, p10: money(1e6 - 20000 * i), p25: money(1e6 - 9000 * i), p50: money(1e6), p75: money(1e6 + 11000 * i), p90: money(1e6 + 30000 * i) })),
      worst_5: "-0.3", best_5: "0.5", worst_5_usd: money(7e5), best_5_usd: money(15e5), loss_share: "0.483", fall_share: "0.996", typical_fall: "0.22", paths: 5000,
      fall_limit_pct: "20.000000", fall_limit_is_policy: false,
      history: { from: "2022-01-19", to: "2026-01-14", covered: "1", without_history: ["CCC"], starts_late: "BBB", providers: ["YAHOO_UNOFFICIAL"], days: 1000 },
      backtests: [{ months: 1, tests: 46, inside: 38, below: 1, above: 7, fits: true }, { months: 3, tests: 4, inside: 1, below: 3, above: 0, fits: null }],
    } });
  });
  const panel = page.getByRole("tabpanel");
  await page.getByRole("button", { name: "2 años", exact: true }).click();
  await expect(panel).toContainText("48 de cada 100");
  await expect(panel).toContainText("más de 99 de cada 100");
  await expect(panel.getByRole("row", { name: /^1 mes/ })).toContainText("38 de 46");
  await expect(panel.getByRole("row", { name: /^3 meses/ })).toContainText("muy pocas veces");
  await panel.getByText("Ver mes por mes").click();
  await expect(panel.getByRole("table", { name: "Valor de la cartera en cada mes, en USD" }).getByRole("row")).toHaveCount(26);
  const asked = page.waitForRequest((r) => r.url().includes("annual_pct=-7.5"));
  await panel.getByLabel("Rendimiento anual que supones (%)").fill("-7.5");
  await panel.getByRole("button", { name: "Aplicar" }).click();
  await asked;
  const fan = panel.getByRole("img", { name: /^Rango del valor/ });
  for (const width of [320, 390, 768, 1280]) {
    await page.setViewportSize({ width, height: 800 });
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth), `a ${width} px`).toBeLessThanOrEqual(0);
    for (const box of await panel.locator(".tablewrap").all()) expect(await box.evaluate((e) => e.scrollWidth - e.clientWidth), `tabla a ${width} px`).toBeLessThanOrEqual(0);
    await fan.hover({ position: { x: 9, y: 60 } });
    await expect(panel.locator(".fan-read")).toContainText("Hoy:");
    if (process.env.VER) await page.screenshot({ path: `${process.env.VER}/rango-${width}.png`, fullPage: true });
  }
  expect(errors).toEqual([]);
});

test("la política guarda horizonte, revisión y restricciones", async ({ page }) => {
  await page.route("**/api/v1/portfolio/policies", (route) => route.fulfill({ status: 201, json: {} })); // no deja una política en la base compartida
  await page.goto("/inteligencia");
  await page.getByLabel("Horizonte (años)").fill("10");
  await page.getByLabel("Revisarla cada (meses)").fill("6");
  await page.getByLabel("Restricciones personales").fill("Sin tabacaleras");
  const sent = page.waitForRequest((r) => r.url().endsWith("/portfolio/policies") && r.method() === "POST");
  await page.getByRole("button", { name: "Guardar política" }).click();
  expect((await sent).postDataJSON()).toMatchObject({ horizon_years: "10", review_months: "6", restrictions: "Sin tabacaleras" });
  await expect(page.getByText("Política guardada.")).toBeVisible();
});

test("repartir una aportación entre lo que ya se tiene", async ({ page }) => {
  const errors = watchErrors(page);
  await page.goto("/inteligencia");
  await page.getByRole("tab", { name: "Aportar y rebalancear" }).click();
  const form = page.getByRole("form", { name: "Repartir una aportación" });
  const send = form.getByRole("button", { name: "Repartir" });
  await form.getByLabel("Moneda").selectOption("USD");
  await form.getByLabel("Aportación", { exact: true }).fill("0");
  await send.click();
  await expect(page.locator("p[role=alert]")).toBeVisible();
  await form.getByLabel("Aportación", { exact: true }).fill("1,000");
  await send.click();
  const result = page.getByRole("region", { name: "Reparto de la aportación" });
  await expect(result).toContainText("$1,000.00");
  const table = result.getByRole("table", { name: "Cuánto tocaría a cada emisora" });
  const all = await table.locator("tbody tr").count();
  expect(all).toBeGreaterThan(1);
  await form.getByLabel("Cómo repartirla").selectOption("smallest");
  await expect(form.getByText(/No mira si son buenas o malas/)).toBeVisible();
  await form.getByLabel("Solo entre estas").fill("aaa");
  await send.click();
  await expect(table.locator("tbody tr")).toHaveCount(1);
  await expect(table).toContainText("AAA");
  for (const width of [320, 390, 1280]) {
    await page.setViewportSize({ width, height: 900 });
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
    expect(await result.locator(".tablewrap").evaluate((e) => e.scrollWidth - e.clientWidth), `tabla a ${width} px`).toBeLessThanOrEqual(0);
    if (process.env.VER) await page.locator(".intel-panel, main").last().screenshot({ path: `${process.env.VER}/reparto${width}.png` });
  }
  expect(errors.filter((e) => !/400/.test(e))).toEqual([]);
});

test("un shock a medias se avisa y la tesis se guarda con su emisora y en español", async ({ page }) => {
  await page.goto("/inteligencia");
  await page.getByRole("tab", { name: "Escenarios" }).click();
  await page.getByLabel("Cambio del dólar (%)").fill("5");
  await page.getByLabel("Qué cambia").selectOption("Una emisora");
  await page.getByLabel("Emisora", { exact: true }).fill("AAA");
  await page.getByRole("button", { name: "Simular" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "Indica qué cambia y cuánto" })).toBeVisible();
  await page.getByLabel("Cambio del dólar (%)").fill(""); // la base ficticia no tiene tipo de cambio
  await page.getByLabel("Cuánto (%)").fill("-10");
  await page.getByRole("button", { name: "Simular" }).click();
  await expect(page.getByRole("table", { name: "Impacto por posición" }).getByRole("row", { name: /^AAA/ })).toContainText("-10.00%");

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

test("riesgo: caída de la cartera contra la política y parte del riesgo por emisora", async ({ page }) => {
  const asset = { observations: 250, from: "2025-12-26", to: "2026-12-23", annualized_volatility: "0.31", max_drawdown: "-0.2", return_over_window: "0.1", beta: "1.1" };
  const fall = { value: "-0.184210", peak_date: "2026-02-03", trough_date: "2026-04-08", recovered_date: null, value_usd: "-1842.10", limit_pct: "15", over_limit: true };
  const body = { evaluable: true, window: { from: "2025-12-26", to: "2026-12-23" }, index: "VOO", assets: { AAA: asset, BBB: asset }, correlation_matrix: {}, average_pairwise_correlation: null, warnings: [], disclaimer: "Métricas históricas.", provenance: [], fx: null,
    portfolio: { annualized_volatility: "0.23", observations: 250, from: "2025-12-26", to: "2026-12-23", covered_share_of_invested: "1", diversification_benefit: "0.2", beta: "1.1", daily_losses: null, worst_fall: fall, risk_shares: { AAA: "1.05", BBB: "-0.05" } } };
  await page.route("**/api/v1/portfolio/risk*", (route) => route.fulfill({ json: body }));
  await page.goto("/inteligencia");
  await page.getByRole("tab", { name: "Riesgo histórico" }).click();
  const stat = page.locator(".stat").filter({ hasText: "Mayor caída de tu cartera de hoy" });
  await expect(stat).toContainText("-18.4%");
  await expect(stat).toContainText("sin recuperar en la ventana");
  await expect(page.getByText(/más que el 15.* que pusiste como tolerable/)).toBeVisible();
  await expect(page.getByRole("row", { name: /^AAA/ }).first()).toContainText("105.0%");
  await expect(page.getByRole("row", { name: /^BBB/ }).first()).toContainText("-5.0%");
  for (const width of [390, 1280]) {
    await page.setViewportSize({ width, height: 900 });
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
    if (process.env.VER) await page.screenshot({ path: `${process.env.VER}/caida${width}.png`, fullPage: true });
  }
  Object.assign(fall, { value: "-0.05", recovered_date: "2026-05-20", over_limit: false });
  await page.getByRole("button", { name: "Recalcular" }).click();
  await expect(stat).toContainText("recuperada el");
  await expect(page.getByText(/no supera el 15/)).toBeVisible();
});

test("la caída máxima tolerable se guarda en la política", async ({ page }) => {
  await page.goto("/inteligencia");
  await page.getByLabel("Caída máxima tolerable (%)").fill("20");
  const sent = page.waitForRequest((r) => r.url().includes("/portfolio/policies") && r.method() === "POST");
  await page.getByRole("button", { name: "Guardar política" }).click();
  expect(Number((await sent).postDataJSON().max_drawdown_pct)).toBe(20);
  await expect(page.getByText("Política guardada.")).toBeVisible();
  // Al volver, el formulario trae lo guardado: cambiar un límite no borra los demás.
  await page.reload();
  await expect(page.getByLabel("Caída máxima tolerable (%)")).toHaveValue("20");
  await page.getByLabel("Máximo por posición (%)").fill("90");
  const again = page.waitForRequest((r) => r.url().includes("/portfolio/policies") && r.method() === "POST");
  await page.getByRole("button", { name: "Guardar política" }).click();
  expect((await again).postDataJSON()).toMatchObject({ max_drawdown_pct: expect.anything(), max_position_pct: expect.anything() });
});

test("la exposición agrupa por sector y avisa si uno supera el límite de la política", async ({ page }) => {
  const errors = watchErrors(page);
  await page.route("**/api/v1/portfolio/exposure", async (route) => {
    const body = await (await route.fetch()).json();
    body.by_industry = {
      Semiconductores: { value: "600.00", weight: "0.600000", tickers: ["AMD", "AVGO", "MU", "NVDA", "TSM"] },
      "Farmacéuticas y biotecnología": { value: "300.00", weight: "0.300000", tickers: ["HALO"] },
      CASH: { value: "100.00", weight: "0.100000", tickers: ["CASH"] },
    };
    body.breaches = [{ type: "industry", subject: "Semiconductores", weight_pct: "60.000000", limit_pct: "35.000000", excess_pct: "25.000000" }];
    await route.fulfill({ json: body });
  });
  await page.goto("/inteligencia");
  const table = page.getByRole("table", { name: "Por sector" });
  await expect(table.getByRole("row", { name: /Semiconductores/ })).toContainText("AMD, AVGO, MU, NVDA, TSM");
  await expect(table.getByRole("row", { name: /^Efectivo/ })).toContainText("10.0%");
  await expect(page.getByText(/Sector Semiconductores sobre el límite: 60\.00% \(límite 35\.00%; exceso 25\.00%\)/)).toBeVisible();
  for (const width of [320, 390, 1280]) {
    await page.setViewportSize({ width, height: 900 });
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
    const card = page.locator(".intel-weight").filter({ has: table });
    expect(await card.locator(".tablewrap").evaluate((el) => el.scrollWidth - el.clientWidth), `tabla a ${width} px`).toBeLessThanOrEqual(0);
    if (process.env.VER) await card.screenshot({ path: `${process.env.VER}/sector${width}.png` });
  }
  await page.getByLabel("Máximo por sector (%)").fill("35");
  const sent = page.waitForRequest((r) => r.url().includes("/portfolio/policies") && r.method() === "POST");
  await page.getByRole("button", { name: "Guardar política" }).click();
  expect(Number((await sent).postDataJSON().max_industry_pct)).toBe(35);
  await expect(page.getByText("Política guardada.")).toBeVisible();
  await page.reload();
  await expect(page.getByLabel("Máximo por sector (%)")).toHaveValue("35");
  expect(errors).toEqual([]);
});

test("escenarios: la cartera de hoy en las caídas pasadas del mercado", async ({ page }) => {
  const errors = watchErrors(page);
  const row = (ticker, change, usd, estimated = false) => ({ ticker, change, change_usd: usd, estimated });
  const positions = [row("AAA", "-0.4521", "-123456.78"), row("BBB", "-0.10", "-1000.00", true), row("ORO", "0.05", "50.00")];
  const full = {
    evaluable: true, reason: null, value_usd: "1234567.89", excluded: ["SINP"], index: "VOO", from: "2022-01-03", to: "2026-01-14", providers: ["YAHOO_UNOFFICIAL"], provenance: null, fx: null,
    falls: [
      { from: "2025-02-19", to: "2025-04-08", recovered: null, index: "-0.1890", portfolio: "-0.2512", change_usd: "-124406.78", estimated_weight: "0", positions },
      { from: "2022-01-03", to: "2022-10-12", recovered: "2024-01-19", index: "-0.2536", portfolio: "-0.3311", change_usd: "-124406.78", estimated_weight: "0.084", positions },
    ],
    drops: ["-0.10", "-0.20", "-0.30"].map((index) => ({ index, portfolio: String(Number(index) * 1.3), change_usd: "-124406.78", estimated_weight: "0", positions })),
  };
  let body = full;
  await page.route("**/api/v1/portfolio/past-falls", (route) => route.fulfill({ json: body }));
  await page.goto("/inteligencia");
  await page.getByRole("tab", { name: "Escenarios" }).click();
  const card = page.getByRole("region", { name: "Si se repitiera una caída del mercado" });
  await expect(card.getByText("Todavía no vuelve a su máximo")).toBeVisible();
  await expect(card.getByText(/Volvió a su máximo el/)).toBeVisible();
  await expect(card.getByText(/El 8% de tu cartera es una estimación/)).toHaveCount(1);
  await expect(card.getByText(/no se cuentan: SINP/)).toBeVisible();
  await expect(card.getByRole("row", { name: /^20% −26\.0/ })).toBeVisible();
  for (const summary of await card.getByText("Ver cada emisora").all()) await summary.click();
  await expect(card.getByRole("row", { name: /BBB\s*Estimada/ })).toHaveCount(2);
  for (const width of [320, 390, 1280]) {
    await page.setViewportSize({ width, height: 900 });
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
    for (const wrap of await card.locator(".tablewrap").all()) expect(await wrap.evaluate((e) => e.scrollWidth - e.clientWidth), `tabla a ${width} px`).toBeLessThanOrEqual(0);
    if (process.env.VER) await card.screenshot({ path: `${process.env.VER}/caidas${width}.png` });
  }
  body = { ...full, evaluable: false, reason: "Faltan los cierres de VOO.", falls: [], drops: [] };
  await page.reload();
  await page.getByRole("tab", { name: "Escenarios" }).click();
  await expect(card.getByText("Faltan los cierres de VOO.")).toBeVisible();
  expect(errors).toEqual([]);
});
