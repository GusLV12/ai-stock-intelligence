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
