// Cuadre de efectivo: el servidor se simula; el cálculo está cubierto por pytest (test_statement_cash.py).
import { expect, test } from "@playwright/test";
import { login, watchErrors } from "./helpers.mjs";

const row = (period, extra) => ({ period, opening: "0.00", statement: "10.00", book: "10.00", difference: "0.00", filename: "x.pdf", status: "ok", parts: [], estimated: 0, pending: null, ...extra });
const DATA = {
  currency: "USD", tolerance: "0.05", missing: ["2026-05-01"], summary: { ok: 1, difference: 2, not_evaluable: 1 },
  rows: [
    row("2026-07-01", { status: "difference", book: "110.00", difference: "100.00",
      parts: [{ name: "Compras y ventas", statement: "-100.00", book: "0.00", difference: "100.00" }],
      pending: { count: 2, tickers: ["AAA", "BBB"], amount: "-100.00", explains: true, awaits: null } }),
    row("2026-06-01", { status: "difference", book: "1250.50", difference: "1240.50",
      parts: [{ name: "Retiros", statement: "-1240.50", book: "0.00", difference: "1240.50" }] }),
    row("2026-04-01", {}),
    { period: "2026-03-01", opening: "0.00", statement: "5.00", filename: "x.pdf", status: "not_evaluable", reason: "Tu libro empieza con saldos de apertura del 31/03/2026: no cubre este mes.", parts: [] },
  ],
};
const EMPTY = { ...DATA, rows: [], missing: [], summary: { ok: 0, difference: 0, not_evaluable: 0 } };

test("sube los estados y dice qué mes no cuadra y por qué", async ({ page }) => {
  const errors = watchErrors(page);
  await page.route("**/api/v1/imports/statement-cash**", (route) => route.fulfill({
    json: route.request().method() === "POST"
      ? { ...DATA, documents: [{ name: "Stmt.pdf", result: "saved" }, { name: "Confirm.pdf", result: "error", error: "x" }] }
      : EMPTY,
  }));
  await login(page);
  await page.goto("/efectivo");
  await expect(page.getByRole("heading", { name: "Todavía no hay estados" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Comparar" })).toBeDisabled();
  await page.getByLabel(/Estados de cuenta/).setInputFiles([{ name: "Stmt.pdf", mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.4") }]);
  await page.getByRole("button", { name: "Comparar" }).click();
  await expect(page.getByRole("heading", { name: "1 mes no cuadra" })).toBeVisible();
  const june = page.getByRole("row", { name: /junio de 2026/ });
  await expect(june).toContainText("No cuadra");
  await expect(june).toContainText("Retiros: el estado dice −$1,240.50 y tu libro $0.00.");
  await expect(page.getByRole("row", { name: /julio de 2026/ })).toContainText("Explican la diferencia");
  await expect(page.getByRole("row", { name: /marzo de 2026/ })).toContainText("No evaluable");
  await expect(page.getByText(/Sin estado de mayo de 2026/)).toBeVisible();
  await expect(page.getByText(/legibles: Confirm\.pdf/)).toBeVisible();
  expect(errors).toEqual([]);
});

test("un mes que espera el estado siguiente dice cuál y por qué", async ({ page }) => {
  const [first] = DATA.rows;
  const json = { ...DATA, missing: [], summary: { ok: 0, difference: 1, not_evaluable: 0 }, rows: [{ ...first, pending: { ...first.pending, awaits: "2026-08-01" } }] };
  await page.route("**/api/v1/imports/statement-cash**", (route) => route.fulfill({ json }));
  await login(page);
  await page.goto("/efectivo");
  await expect(page.getByRole("heading", { name: "Cuadre de efectivo" })).toBeVisible();
  const july = page.getByRole("row", { name: /julio de 2026/ });
  await expect(july).toContainText("Espera agosto");
  await expect(july).toContainText("Este estado ya está cargado");
  await expect(july).toContainText("cuando subas el estado de agosto de 2026");
  if (process.env.CAPTURAS) await page.screenshot({ path: `${process.env.CAPTURAS}/espera.png` });
});

test("el selector de archivos cabe en un celular aunque el navegador lo dibuje ancho", async ({ page }) => {
  await login(page);
  for (const path of ["/efectivo", "/historial", "/asistente"]) {
    await page.goto(path);
    if (path === "/asistente") await page.getByText("Documentos para consultar").click();
    const picker = page.locator('input[type="file"]');
    await expect(picker).toBeVisible();
    // El texto del botón depende del idioma del navegador: se fuerza un ancho mayor que la pantalla.
    await page.addStyleTag({ content: 'input[type="file"] { width: 420px; }' });
    for (const width of [320, 360]) {
      await page.setViewportSize({ width, height: 800 });
      const over = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      expect(over, `${path} a ${width} px`).toBeLessThanOrEqual(0);
      const box = await picker.boundingBox();
      expect(box.x + box.width, `${path} a ${width} px`).toBeLessThanOrEqual(width);
    }
  }
});

for (const width of [320, 1280]) {
  test(`la tabla no se desborda a ${width} px`, async ({ page }) => {
    await page.route("**/api/v1/imports/statement-cash**", (route) => route.fulfill({ json: DATA }));
    await page.setViewportSize({ width, height: 800 });
    await page.goto("/efectivo");
    await expect(page.getByRole("row", { name: /junio de 2026/ })).toBeVisible();
    const over = await page.evaluate(() => {
      const w = document.querySelector(".tablewrap");
      return [document.documentElement.scrollWidth - document.documentElement.clientWidth, w.scrollWidth - w.clientWidth];
    });
    expect(over).toEqual([0, 0]);
    if (process.env.CAPTURAS) await page.screenshot({ path: `${process.env.CAPTURAS}/efectivo-${width}.png`, fullPage: true });
  });
}
