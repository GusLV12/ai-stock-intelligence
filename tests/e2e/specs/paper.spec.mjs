import { expect, test } from "@playwright/test";
import { login, watchErrors } from "./helpers.mjs";

test("paper trading: crear cuenta, simular una compra y dejar una nota en el diario", async ({ page }) => {
  const errors = watchErrors(page);
  await login(page);
  await page.goto("/paper");
  await expect(page.getByRole("heading", { name: "Paper trading" })).toBeVisible();

  await page.getByLabel("Nombre").fill("Cuenta e2e");
  await page.getByLabel("Capital inicial (USD)").fill("10,000"); // la coma separa miles
  await page.getByRole("button", { name: "Crear cuenta virtual" }).click();
  await expect(page.getByLabel("Cuenta virtual")).toHaveValue(/\d+/);
  await expect(page.getByText("Inicial: $10,000.00 USD")).toBeVisible();

  await page.getByLabel("Emisora", { exact: true }).fill("AAA");
  await page.getByLabel("Cantidad").fill("5");
  await page.getByLabel("Nota (por qué)").fill("prueba e2e");
  await page.getByRole("button", { name: "Simular orden" }).click();

  // Compra a mercado: se ejecuta con deslizamiento adverso (más cara que la referencia) y queda como posición.
  const aviso = await page.getByRole("status").textContent();
  const [, ejecutada, referencia] = aviso.match(/Ejecutada a \$([\d.]+) \(referencia \$([\d.]+)\)/);
  expect(Number(ejecutada)).toBeGreaterThan(Number(referencia));
  expect(Number(ejecutada) / Number(referencia) - 1).toBeCloseTo(0.0005, 4); // 5 pb por defecto
  await expect(page.getByRole("row", { name: new RegExp(`^AAA 5 \\$${ejecutada} \\$${referencia}`) })).toBeVisible();
  await page.getByRole("button", { name: /Órdenes \(/ }).click();
  await expect(page.getByRole("row", { name: new RegExp(`Compra 5 Mercado Ejecutada \\$${referencia} \\$${ejecutada}`) })).toBeVisible();

  await page.getByRole("button", { name: /Diario \(/ }).click();
  await page.getByLabel(/Qué piensas y qué esperas/).fill("Entrada de práctica e2e");
  await page.getByRole("button", { name: "Guardar en el diario" }).click();
  await expect(page.getByText("Entrada de práctica e2e")).toBeVisible();
  expect(errors).toEqual([]);
});

test("paper trading: una orden sin precio conocido se rechaza y no se inventa", async ({ page }) => {
  await login(page);
  await page.goto("/paper");
  await expect(page.getByLabel("Cuenta virtual")).toBeVisible();
  await page.getByLabel("Emisora", { exact: true }).fill("ZZZZ");
  await page.getByLabel("Cantidad").fill("1");
  await page.getByRole("button", { name: "Simular orden" }).click();
  await expect(page.getByText(/rechazada|REJECTED|sin precio|no encontrada/i).first()).toBeVisible();
});

test("paper trading: navegación móvil y movimiento reducido", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.emulateMedia({ reducedMotion: "reduce" });
  await login(page);
  await page.goto("/paper");
  await expect(page.getByRole("heading", { name: "Nueva orden simulada" })).toBeVisible();
  const orders = page.getByRole("button", { name: /Órdenes \(/ });
  await orders.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { name: "Órdenes simuladas" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Reprocesar pendientes" })).toBeVisible();
  await page.getByText("Ver guía completa").click();
  await expect(page.getByText(/Primero crea una cuenta/)).toBeVisible();
});

test("solo las propuestas cargadas se atribuyen al experimento", async ({ page }) => {
  await login(page);
  await page.route("**/api/v1/quant/experiments", (route) => route.fulfill({ json: [{ id: 42, name: "Ejemplo", verdict: "NO_PROMOVIDO" }] }));
  await page.route("**/api/v1/paper/accounts/*/proposal?*", (route) => route.fulfill({ json: { warnings: [], proposals: [{ ticker: "AAA", side: "BUY", quantity: "1", reason: "Ejemplo" }] } }));
  const sent = [];
  await page.route("**/api/v1/paper/accounts/*/orders", (route) => {
    if (route.request().method() === "POST") {
      sent.push(route.request().postDataJSON());
      return route.fulfill({ status: 201, json: { status: "PENDING" } });
    }
    return route.continue();
  });
  await page.goto("/paper");
  await page.getByLabel("Experimento").selectOption("42");
  await page.getByLabel("Emisora", { exact: true }).fill("AAA");
  await page.getByLabel("Cantidad").fill("1");
  await page.getByRole("button", { name: "Simular orden" }).click();
  await expect.poll(() => sent.length).toBe(1);
  expect(sent[0]).not.toHaveProperty("experiment");
  await page.getByRole("button", { name: "Ver propuesta" }).click();
  await page.getByRole("button", { name: "Cargar en el formulario" }).click();
  await page.getByRole("button", { name: "Simular orden" }).click();
  await expect.poll(() => sent.length).toBe(2);
  expect(sent[1].experiment).toBe(42);
  await page.getByRole("button", { name: "Cargar en el formulario" }).click();
  await page.getByLabel("Cantidad").fill("2");
  await page.getByRole("button", { name: "Simular orden" }).click();
  await expect.poll(() => sent.length).toBe(3);
  expect(sent[2]).not.toHaveProperty("experiment");
});

test("los límites se guardan, se avisa al llegar y el cambio queda en el diario", async ({ page }) => {
  const errors = watchErrors(page);
  await page.goto("/paper");
  const limits = page.getByRole("region", { name: "Tus límites" });
  await expect(limits).toContainText("Sin límite de pérdida diaria");
  await limits.getByText("Cambiar límites").click();
  await limits.getByLabel("Pérdida máxima al día (%)").fill("2,5");
  await limits.getByLabel("Máximo de posiciones").fill("1");
  await limits.getByLabel("Máximo invertido (% de la cuenta)").fill("60");
  await limits.getByLabel("Máximo por sector (% de la cuenta)").fill("30");
  await limits.getByLabel("Pérdida máxima por operación (%)").fill("1");
  await limits.getByLabel("Máximo por emisora (% de la cuenta)").fill("25");
  await limits.getByLabel("Comprar desde").fill("00:00");
  await limits.getByLabel("Comprar hasta").fill("23:59");
  const sent = page.waitForRequest((r) => r.url().endsWith("/limits") && r.method() === "PUT");
  await limits.getByRole("button", { name: "Guardar límites" }).click();
  expect((await sent).postDataJSON()).toEqual({ max_daily_loss_pct: "0.025", max_open_positions: "1", max_invested_pct: "0.60", max_sector_pct: "0.30", max_position_pct: "0.25", max_trade_loss_pct: "0.01", buy_from: "00:00", buy_until: "23:59" });
  await expect(limits).toContainText("tu máximo es 2.5%");
  await expect(limits).toContainText("Tu máximo es 60%");
  await expect(limits).toContainText("Tu máximo es 30%. 1 emisora sin sector asignado no cuenta");
  await expect(limits).toContainText("1 de 1"); // la posición de AAA que abrió la primera prueba
  await expect(limits.getByRole("note")).toContainText("no abrir otra");
  await expect(limits).toContainText("00:00 a 23:59");
  // Con un máximo por operación, la compra pide un precio de salida y se rechaza si arriesga de más.
  await page.getByLabel("Emisora", { exact: true }).fill("AAA");
  await page.getByLabel("Cantidad").fill("5");
  const exit = page.getByLabel(/^Precio de salida/);
  await expect(exit).toHaveAttribute("required", "");
  await exit.fill("1");
  await page.getByRole("button", { name: "Simular orden" }).click();
  await expect(page.getByRole("status")).toContainText("tu máximo por operación es 1.00%");
  await page.getByLabel("Lado").selectOption("SELL");
  await expect(exit).toHaveCount(0);
  await page.getByLabel("Lado").selectOption("BUY");
  await page.getByRole("button", { name: /Diario \(/ }).click();
  await expect(page.getByText(/Ahora: pérdida diaria 2.5 %, posiciones abiertas 1/)).toBeVisible();

  await limits.getByText("Cambiar límites").click();
  await limits.getByLabel("Pérdida máxima al día (%)").fill("");
  await limits.getByLabel("Máximo de posiciones").fill("");
  await limits.getByLabel("Máximo invertido (% de la cuenta)").fill("");
  await limits.getByLabel("Máximo por sector (% de la cuenta)").fill("");
  await limits.getByLabel("Pérdida máxima por operación (%)").fill("");
  await limits.getByLabel("Máximo por emisora (% de la cuenta)").fill("");
  await limits.getByLabel("Comprar desde").fill("");
  await limits.getByLabel("Comprar hasta").fill("");
  await limits.getByRole("button", { name: "Guardar límites" }).click();
  await expect(limits).toContainText("Sin límite de pérdida diaria");
  await expect(limits).toContainText("Sin horario");
  await expect(limits).toContainText("35%"); // el de fábrica
  expect(errors).toEqual([]);
});

test("al llegar al precio de salida se avisa, sin vender", async ({ page }) => {
  await page.route(/\/api\/v1\/paper\/accounts\/\d+$/, async (route) => {
    const json = await (await route.fetch()).json();
    json.positions = json.positions.map((p) => ({ ...p, price: "88.500000", stop: "90.000000", below_stop: true }));
    json.limits = { ...json.limits, buy_from: "08:30", buy_until: "15:00", hours_blocked: "Tu horario para comprar es de 08:30 a 15:00, hora de México.", max_trade_loss_pct: "0.010000" };
    await route.fulfill({ json });
  });
  for (const width of [320, 1280]) {
    await page.setViewportSize({ width, height: 800 });
    await page.goto("/paper");
    await expect(page.getByText(/Al precio de salida o por debajo: AAA \(\$88\.50; salida \$90\.00\)/)).toBeVisible();
    await expect(page.getByRole("region", { name: "Tus límites" }).getByRole("note")).toContainText("Ahora solo puedes vender");
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth), `a ${width} px`).toBeLessThanOrEqual(0);
    if (process.env.VER) await page.screenshot({ path: `${process.env.VER}/salida-${width}.png`, fullPage: true });
  }
});

test("al llegar a la pérdida del día se dice por qué no se puede comprar, también en el celular", async ({ page }) => {
  await page.route(/\/api\/v1\/paper\/accounts\/\d+$/, async (route) => {
    const json = await (await route.fetch()).json();
    json.limits = { ...json.limits, max_daily_loss_pct: "0.020000", max_open_positions: 5, max_invested_pct: "0.600000", invested_pct: "0.555500", max_sector_pct: "0.300000", top_sector: { name: "Farmacéuticas y biotecnología", pct: "0.312300" }, without_sector: 2, day_change: "-1234567.890000", day_loss_pct: "0.034100", day_reason: null,
      loss_blocked: "Llegaste a tu límite de pérdida diaria: hoy pierdes 3.41% y tu máximo es 2.00%. Hoy solo puedes vender." };
    await route.fulfill({ json });
  });
  for (const width of [320, 390, 1280]) {
    await page.setViewportSize({ width, height: 800 });
    await page.goto("/paper");
    const limits = page.getByRole("region", { name: "Tus límites" });
    await expect(limits.getByRole("note")).toContainText("Hoy solo puedes vender");
    await expect(limits).toContainText("−$1,234,567.89 USD");
    await limits.getByText("Cambiar límites").click();
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth), `a ${width} px`).toBeLessThanOrEqual(0);
    if (process.env.VER) await limits.screenshot({ path: `${process.env.VER}/limites-${width}.png` });
  }
});
