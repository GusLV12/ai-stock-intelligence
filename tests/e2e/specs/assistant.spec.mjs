import { expect, test } from "@playwright/test";
import { watchErrors } from "./helpers.mjs";

test("asistente: cargar un documento, ver la cita y borrarlo", async ({ page }, testInfo) => {
  const errors = watchErrors(page);
  await page.route("**/api/v1/assistant/chat", (route) => route.fulfill({ json: {
    answer: "El texto habla de dividendos.", model: "simulado", tool_calls: [{ name: "search_documents", ok: true }], unverified_numbers: [],
    sources: [{ tool: "search_documents", passages: [{ document: "politica.txt", page: 1, text: "Política ficticia de dividendos." }] }],
  } }));
  await page.goto("/asistente");
  await page.getByText(/^Documentos para consultar/).click();
  const file = { name: "politica.txt", mimeType: "text/plain", buffer: Buffer.from("Política ficticia de dividendos.") };
  await page.getByLabel("Agregar documento").setInputFiles(file);
  await expect(page.getByText("Documentos para consultar (1)")).toBeVisible();
  await expect(page.getByText("«politica.txt» cargado.")).toBeVisible();
  await page.getByLabel("Pregunta").fill("¿Qué dice el documento de dividendos?");
  await page.getByRole("button", { name: "Enviar" }).click();
  await page.getByText("Fragmentos consultados").click();
  await expect(page.getByText("politica.txt, página 1")).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath("documentos.png"), fullPage: true });
  await page.getByRole("button", { name: "Borrar politica.txt" }).click();
  await page.getByRole("button", { name: "Confirmar" }).click();
  await expect(page.getByText("Documentos para consultar (0)")).toBeVisible();
  await page.setViewportSize({ width: 375, height: 812 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  expect(errors).toEqual([]);
});

test("asistente: muestra los datos que recibió el modelo", async ({ page }, testInfo) => {
  const errors = watchErrors(page);
  await page.route("**/api/v1/assistant/chat", (route) => route.fulfill({ json: {
    answer: "Vendiste AAA.", model: "simulado", tool_calls: [{ name: "get_transactions", ok: true }], unverified_numbers: [],
    sources: [{ tool: "get_transactions" }], omitted: ["BBB", "CCC"],
    facts: [{ tool: "get_transactions", text: "Periodo del 2025-01-01 al 2025-12-31: 1 operaciones: 0 compras y 1 ventas.\n- 2025-07-15 venta AAA: 6.55341237 títulos a 53.86 USD, comisión 0.88 USD (en 2 partes)" }],
  } }));
  await page.setViewportSize({ width: 375, height: 812 });
  await page.goto("/asistente");
  await page.getByLabel("Pregunta").fill("¿Qué vendí en 2025?");
  await page.getByRole("button", { name: "Enviar" }).click();
  await expect(page.getByText("no menciona BBB, CCC")).toBeVisible();
  const detail = page.getByText("6.55341237 títulos");
  await expect(detail).toBeHidden();
  await page.getByText("Datos consultados", { exact: true }).click();
  await expect(detail).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await page.screenshot({ path: testInfo.outputPath("datos.png"), fullPage: true });
  expect(errors).toEqual([]);
});
