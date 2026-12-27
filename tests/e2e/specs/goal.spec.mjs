import { expect, test } from "@playwright/test";
import { watchErrors } from "./helpers.mjs";

const PATH = "**/api/v1/portfolio/goal";
const future = (years) => `${new Date().getFullYear() + years}-01`;

test("se guarda una meta, se ven sus escenarios y se puede quitar", async ({ page }) => {
  const errors = watchErrors(page);
  await page.goto("/meta");
  await page.getByLabel("Cuánto quieres juntar").fill("50,000");
  await page.getByRole("combobox", { name: "Moneda" }).selectOption("USD");
  await page.getByLabel("Para cuándo").fill(future(6));
  await page.getByLabel("Cuánto aportas al mes").fill("100");
  const saved = page.waitForResponse((r) => r.url().endsWith("/portfolio/goal") && r.request().method() === "PUT");
  await page.getByRole("button", { name: "Guardar y ver escenarios" }).click();
  const data = await (await saved).json();
  expect(data.goal.amount).toBe("50000.000000"); // la coma separa miles

  const result = page.getByRole("region", { name: "Escenarios de tu meta" });
  await expect(result.getByRole("progressbar", { name: "Avance hacia la meta" })).toBeVisible();
  await expect(result.getByRole("note")).toContainText("no una predicción");
  const low = result.getByRole("article", { name: "Escenario bajo" });
  await expect(low).toContainText("0% al año");
  await expect(low).toContainText("No llega a tiempo");
  await expect(result.getByRole("article")).toHaveCount(3);
  await expect(result).toContainText("No se puede ver con altibajos"); // la base ficticia no tiene un año de cierres
  await result.getByText("Ver año por año").click();
  await expect(result.getByRole("table").getByRole("row")).toHaveCount(data.projection.path.length + 1);

  await page.reload();
  await expect(page.getByLabel("Cuánto quieres juntar")).toHaveValue("50,000");
  await page.getByLabel("Bajo (%)").fill("20");
  await page.getByRole("button", { name: "Guardar cambios" }).click();
  await expect(page.locator("main").getByRole("alert")).toContainText("Ordena los rendimientos");
  await expect(page.getByLabel("Bajo (%)")).toHaveValue("20"); // no se pierde lo escrito

  await page.getByRole("button", { name: "Quitar meta" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Quitar" }).click();
  await expect(page.getByRole("button", { name: "Guardar y ver escenarios" })).toBeVisible();
  await expect(page.getByLabel("Cuánto quieres juntar")).toHaveValue("");
  await expect(result).toHaveCount(0);
  expect(errors.filter((e) => !/400/.test(e))).toEqual([]);
});

test("la meta cabe en el celular y dice cuando no se puede calcular", async ({ page }) => {
  const goal = {
    amount: "999999999999.990000", currency: "MXN", target_month: "2060-01-01", monthly: "123456789.120000",
    low_pct: "-5.500000", mid_pct: "5.000000", high_pct: "10.000000", inflation_pct: "4.000000", updated_at: "2026-01-01T00:00:00Z",
  };
  const row = (name, annual_pct, reached_month) => ({
    name, annual_pct, final: "888888888888.880000", growth: "-777777777777.770000", difference: "-111111111111.110000", reaches: false,
    reached_month, monthly_needed: "222222222222.220000", final_today: "333333333333.330000",
  });
  const start = { value: "555555555.550000", reason: null, warnings: ["No incluye el efectivo de alguna cuenta."], price_age_hours: 3, fx: { rate: "19.920000", provider: "BANXICO_FIX", observed_at: "2026-01-01T00:00:00Z" } };
  const base = { goal, start, today: "2026-01-15", reason: null, note: "Son escenarios, no una predicción." };
  const wide = { low: "11111111111.110000", high: "888888888888.880000", reach_share: "0.0040000000" };
  let reply = {
    ...base,
    swings: { reason: null, paths: 1000, from: "2022-01-19", to: "2026-01-14", scenarios: { low: wide, mid: { ...wide, reach_share: "0.407" }, high: { ...wide, reach_share: "1" } } },
    projection: {
      months: 408, start: start.value, contributed: "50370369960.960000", progress_pct: "0.055556", rate_needed_pct: null, target_today: "263552145000.000000",
      scenarios: [row("low", "-5.500000", null), row("mid", "5.000000", "2059-01-01"), row("high", "10.000000", "2026-01-01")],
      path: [{ month: "2060-01-01", paid: "50925925516.510000", values: { low: "1.000000", mid: "2.000000", high: "888888888888.880000" } }],
    },
  };
  await page.route(PATH, (route) => route.fulfill({ json: reply }));
  for (const width of [320, 390, 768, 1280]) {
    await page.setViewportSize({ width, height: 800 });
    await page.goto("/meta");
    const result = page.getByRole("region", { name: "Escenarios de tu meta" });
    await expect(result).toContainText("ni con un rendimiento de 100%");
    await result.getByText("Ver año por año").click();
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth), `a ${width} px`).toBeLessThanOrEqual(0);
    const swings = result.getByRole("region", { name: "¿Y si no crece parejo?" });
    await expect(swings.getByRole("row").nth(1)).toContainText("menos de 1 de cada 100");
    await expect(swings.getByRole("row").nth(2)).toContainText("41 de cada 100");
    expect(await swings.locator(".tablewrap").evaluate((e) => e.scrollWidth - e.clientWidth), `tabla a ${width} px`).toBeLessThanOrEqual(0);
    if (process.env.VER) await page.screenshot({ path: `${process.env.VER}/meta-${width}.png`, fullPage: true });
  }
  await expect(page.getByRole("article", { name: "Escenario bajo" })).toContainText("Más de 50 años");
  await expect(page.getByRole("article", { name: "Escenario alto" })).toContainText("Ya la tienes");
  reply = { ...base, start: { ...start, value: null }, projection: null, reason: "No se puede calcular desde lo que tienes hoy. Falta el precio de AAA." };
  await page.reload();
  await expect(page.getByText("Falta el precio de AAA")).toBeVisible();
  await expect(page.getByRole("progressbar")).toHaveCount(0);
});
