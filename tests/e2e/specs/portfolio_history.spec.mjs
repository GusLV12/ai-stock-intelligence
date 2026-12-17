// Libro desde estados de cuenta: el servidor se simula; la lógica real está cubierta por pytest (test_anchor.py).
import { expect, test } from "@playwright/test";
import { login, watchErrors } from "./helpers.mjs";

const RESULT = {
  from: "2026-06-01", to: "2026-07-31", replaced_openings: 1, trades: 3, cash_events: 2, already_in_ledger: 0,
  positions: 2, documents: 2, unreadable: [], applied: false, backup: null,
  openings: [{ ticker: "AAA", quantity: "2", cost_basis: "20.00", basis: "costo total del estado menos compras del mes" }],
};

test("el libro desde estados se revisa antes de guardarse", async ({ page }) => {
  const errors = watchErrors(page);
  const sent = [];
  await page.route("**/api/v1/imports/statement-history", (route) => {
    const confirm = (route.request().postData() ?? "").includes('name="confirm"');
    sent.push(confirm);
    route.fulfill({ json: { ...RESULT, applied: confirm, backup: confirm ? "db-prueba.sqlite3" : null } });
  });
  await login(page);
  await page.goto("/historial");
  await expect(page.getByLabel("Cuenta GBM")).toHaveValue(/.+/);
  await page.getByLabel(/Estados y confirmaciones/).setInputFiles([{ name: "Stmt_jun.pdf", mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.4") }]);
  await page.getByRole("button", { name: "Revisar sin guardar" }).click();
  await expect(page.getByRole("heading", { name: "Lo que se guardaría" })).toBeVisible();
  await expect(page.getByRole("rowheader", { name: "AAA" })).toBeVisible();
  expect(sent).toEqual([false]);
  await page.getByRole("button", { name: "Guardar en mi libro" }).click();
  await expect(page.getByText(/Libro actualizado/)).toBeVisible();
  expect(sent).toEqual([false, true]);
  expect(errors).toEqual([]);
});
