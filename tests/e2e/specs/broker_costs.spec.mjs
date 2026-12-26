import { expect, test } from "@playwright/test";

const COMMISSIONS = { USD: { count: 12, traded: "12345.67", fees: "30.86", pct: "0.25", estimated: 2, years: [
  { year: 2026, count: 10, traded: "10345.67", fees: "25.86", pct: "0.25" }, { year: 2025, count: 2, traded: "2000.00", fees: "5.00", pct: "0.25" }] } };
const PENDING = [
  { id: 7, kind: "DEPOSIT", date: "2026-03-03", amount: "100.00" }, { id: 8, kind: "WITHDRAWAL", date: "2026-02-10", amount: "50.00" }];
const ROW = { ...PENDING[0], exchanged_on: "2026-03-02", pesos: "12345.67", rate: "20.2000", fix: "20.0000", fix_date: "2026-03-02", cost: "120.00", cost_pct: "1.00" };
const NOTED = { rows: [ROW, { ...PENDING[1], exchanged_on: null, pesos: "990.00", rate: "19.8000", fix: null, fix_date: null, cost: null, cost_pct: null }], pending: [], summary: { count: 1, cost: "120.00", pct: "1.00" } };

test("lo que cobra el broker: comisiones, pesos anotados y quitar una nota", async ({ page }) => {
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  const sent = [];
  await page.route("**/api/v1/portfolio/broker-costs", (route) => route.fulfill({ json: { commissions: COMMISSIONS, exchange: { rows: [], pending: PENDING, summary: null } } }));
  await page.route("**/api/v1/portfolio/broker-costs/*", (route) => {
    const request = route.request();
    sent.push([request.method(), request.url().split("/").pop(), request.postDataJSON()]);
    if (sent.length === 1) return route.fulfill({ status: 400, json: { pesos: "Con esos pesos el dólar sale a 202.0000 y el FIX era 20.0000. Revisa el importe y la fecha." } });
    return route.fulfill({ json: request.method() === "DELETE" ? { rows: [], pending: PENDING, summary: null } : NOTED });
  });
  await page.goto("/movimientos");
  const card = page.getByRole("region", { name: "Lo que te cobra tu broker" });
  await expect(card.getByText("$30.86 USD")).toBeVisible();
  await expect(card.getByText("Falta saber cuántos pesos salieron de tu cuenta")).toBeVisible();
  await expect(card.getByText(/No cuenta 2 operaciones estimadas/)).toBeVisible();

  await card.getByText("Comisiones por año", { exact: true }).click();
  await card.getByRole("button", { name: "Anotar los pesos que cambiaste" }).click();
  await card.getByLabel("Movimiento en dólares").selectOption("7");
  await card.getByLabel("Pesos (MXN)").fill("20,200");
  await card.getByRole("button", { name: "Guardar pesos" }).click();
  await expect(card.getByRole("alert")).toContainText("Revisa el importe");
  await expect(card.getByLabel("Pesos (MXN)")).toHaveValue("20,200"); // lo escrito no se pierde
  await card.getByLabel("Pesos (MXN)").fill("2,020");
  await card.getByLabel("Día del cambio (opcional)").fill("2026-03-02");
  await card.getByRole("button", { name: "Guardar pesos" }).click();
  await expect(card.getByText(/1.00% frente al FIX, en 1 cambio anotado de 2/)).toBeVisible();
  await expect(card.getByText("Sin FIX guardado")).toBeVisible();
  expect(sent.slice(0, 2)).toEqual([
    ["PUT", "7", { pesos: "20200", exchanged_on: null }], ["PUT", "7", { pesos: "2020", exchanged_on: "2026-03-02" }]]);

  for (const width of [320, 390, 1280]) {
    await page.setViewportSize({ width, height: 900 });
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
    for (const table of await card.locator(".tablewrap").all()) expect(await table.evaluate((el) => el.scrollWidth - el.clientWidth), `tabla a ${width} px`).toBeLessThanOrEqual(0);
    if (process.env.VER) await card.screenshot({ path: `${process.env.VER}/costos${width}.png` });
  }
  await card.getByRole("button", { name: /Quitar los pesos del depósito/ }).click();
  await expect(card.getByText("Falta saber cuántos pesos salieron de tu cuenta")).toBeVisible();
  expect(sent[2].slice(0, 2)).toEqual(["DELETE", "7"]);
  expect(errors).toEqual([]);
});
