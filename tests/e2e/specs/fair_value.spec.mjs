import { expect, test } from "@playwright/test";

test("cálculo previo, modos e historial sin datos reales", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.clock.setFixedTime(new Date("2026-11-24T02:30:00Z"));
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/fair-value");
  await page.getByRole("button", { name: "Cargar ejemplo ficticio" }).click();
  await expect(page.getByText("Datos de ejemplo: no corresponden")).toBeVisible();
  await page.getByRole("button", { name: "2. DCF" }).click();
  await page.getByLabel("FCFF del último año").fill("125");
  await page.getByRole("button", { name: "Modo avanzado" }).click();
  await expect(page.getByLabel("FCFF del último año")).toHaveValue("125");
  await page.getByRole("button", { name: "Modo guiado" }).click();
  await expect(page.getByLabel("FCFF del último año")).toHaveValue("125");
  await page.getByRole("button", { name: "Calcular sin guardar" }).click();
  await expect(page.getByText("Cálculo sin guardar", { exact: false })).toBeVisible();
  await expect(page.getByText("Aún no hay valoraciones guardadas.")).toBeVisible();
  await page.getByRole("button", { name: "Guardar valoración" }).click();
  await expect(page.getByText(/Guardada como valoración/)).toBeVisible();
  await page.getByRole("button", { name: "Ver detalle" }).first().click();
  await expect(page.getByText("Supuestos guardados")).toBeVisible();
});

test("cargar una emisora muestra procedencia y datos faltantes", async ({ page }) => {
  await page.goto("/fair-value");
  await page.getByLabel("Buscar acción por símbolo o nombre").fill("AAA");
  await page.getByRole("button", { name: "Cargar acción" }).first().click();
  await expect(page.getByRole("heading", { name: "Acción seleccionada" })).toBeVisible();
  await expect(page.locator(".fv-source")).toContainText("Fuente:");
  await expect(page.locator(".fv-source")).toContainText("Estados financieros:");
});

test("los datos publicados se copian al formulario y los supuestos siguen siendo del usuario", async ({ page }) => {
  await page.route("**/fair-value-inputs", (route) => route.fulfill({ json: {
    reason: null, fiscal_year: 2024, period_end: "2024-12-31", source: "YAHOO_UNOFFICIAL", currency: "USD", fcff_base: "1000", net_debt: "-200",
    diluted_shares: "100", eps: "4.5000", bank: false, metrics: { pe: "4.5000", p_b: "20.0000", ev_ebitda: "1500" },
    peers: [{ ticker: "PEERA", pe: "10.00", ev_ebitda: "6.00" }, { ticker: "PEERB", pe: "12.00", ev_ebitda: "7.00" }, { ticker: "PEERC", pe: "14.00", p_b: "2.00", ev_ebitda: "8.00" }],
    revenue_growth: { pct: "8.0", from: 2021, to: 2024 }, fcf_growth: null, notes: [],
  } }));
  await page.setViewportSize({ width: 320, height: 800 });
  await page.goto("/fair-value");
  await page.getByLabel("Buscar acción por símbolo o nombre").fill("AAA");
  await page.getByRole("button", { name: "Cargar acción" }).first().click();
  await expect(page.getByText("ingresos 8.0% (2021–2024)", { exact: false })).toBeVisible();
  await page.getByRole("button", { name: "Modo avanzado" }).click();
  await page.getByLabel("WACC (%)", { exact: true }).fill("10");
  await page.getByRole("button", { name: "Usar estos datos" }).click();
  const field = (name) => page.locator(`[name="${name}"]`);
  await expect(field("fcff_base")).toHaveValue("1000");
  await expect(field("net_debt")).toHaveValue("-200");
  await expect(field("rel_metric")).toHaveValue("4.5000");
  await expect(field("rel_multiples")).toHaveValue("10.00, 12.00, 14.00");
  await expect(field("wacc")).toHaveValue("10"); // lo que ya había escrito el usuario no se toca
  await expect(field("growth")).toHaveValue("");
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await field("growth").fill("0");
  await field("years").fill("5");
  await field("terminal_growth").fill("0");
  await page.getByRole("button", { name: "Calcular sin guardar" }).click();
  await expect(page.getByRole("row", { name: /Flujo de caja descontado/ })).toContainText("102"); // (1000 / 10 % + 200) / 100
  await expect(page.getByRole("row", { name: /Múltiplo P\/E/ })).toContainText("54");
  await field("rel_method").selectOption("p_b"); // solo un comparable lo tiene
  await expect(field("rel_metric")).toHaveValue("");
  await field("rel_method").selectOption("ev_ebitda");
  await expect(field("rel_multiples")).toHaveValue("6.00, 7.00, 8.00");
  await page.getByRole("button", { name: "Calcular sin guardar" }).click();
  await expect(page.getByRole("row", { name: /Múltiplo EV\/EBITDA/ })).toContainText("107"); // (1500 × 7 + 200) / 100
});

test("un banco se valora por el retorno sobre su capital", async ({ page }) => {
  await page.route("**/fair-value-inputs", (route) => route.fulfill({ json: {
    reason: null, fiscal_year: 2024, period_end: "2024-12-31", source: "YAHOO_UNOFFICIAL", currency: "USD", fcff_base: null, net_debt: null,
    diluted_shares: "100", eps: "3.0000", book_value: "20.0000", dividend_12m: null, bank: true, metrics: { pe: "3.0000", p_b: "20.0000" }, peers: [],
    roe: [{ year: 2024, pct: "15.0" }, { year: 2023, pct: "13.0" }], revenue_growth: null, fcf_growth: null, notes: [],
  } }));
  await page.setViewportSize({ width: 320, height: 800 });
  await page.goto("/fair-value");
  await page.getByLabel("Buscar acción por símbolo o nombre").fill("AAA");
  await page.getByRole("button", { name: "Cargar acción" }).first().click();
  await expect(page.getByText("15.0% en 2024, 13.0% en 2023", { exact: false })).toBeVisible();
  await expect(page.locator(".fv-inputs-card")).not.toContainText("Deuda neta");
  await page.locator('[name="sector_kind"]').selectOption("bank");
  await page.getByRole("button", { name: "Usar estos datos" }).click();
  await expect(page.getByLabel("Valor en libros por acción", { exact: true })).toHaveValue("20.0000"); // abre el paso Capital
  await page.getByLabel(/ROE esperado/).fill("15");
  await page.getByLabel(/Costo de capital propio/).fill("10");
  await page.getByLabel(/Utilidad que reparte/).fill("100");
  await page.getByLabel(/Años con ese ROE/).fill("2");
  await page.getByRole("button", { name: "Calcular sin guardar" }).click();
  await expect(page.getByRole("row", { name: /Retorno sobre capital/ })).toContainText("21.74"); // 20 + 1/1.1 + 1/1.21
  await expect(page.getByText("ROE implícito en el precio")).toBeVisible();
  await expect(page.getByText(/^Retorno sobre capital: No revisa el capital regulatorio/)).toBeVisible();
  for (const width of [320, 1280]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    if (process.env.VER) await page.screenshot({ path: `${process.env.VER}/banco${width}.png`, fullPage: true });
  }
});

test("los estados financieros se piden por partes hasta terminar", async ({ page }) => {
  const bodies = [], left = [6, 2, 0, 0];
  await page.route("**/multiples/refresh", async (route) => {
    bodies.push(route.request().postDataJSON());
    await route.fulfill({ json: { done: bodies.length > 3 ? 1 : 4, stopped: null, retry_after: 0, remaining: left[bodies.length - 1] } });
  });
  await page.goto("/fair-value");
  await expect(page.getByText("Listo: 12 emisoras consultadas.")).toBeVisible();
  expect(bodies).toEqual([{ auto: true }, { auto: true }, { auto: true }]);
  await page.getByRole("button", { name: "Actualizar estados financieros" }).click();
  await expect(page.getByText("Listo: 1 emisora consultada.")).toBeVisible();
  expect(new Date(bodies[3].since).getTime()).toBeGreaterThan(0);
});
