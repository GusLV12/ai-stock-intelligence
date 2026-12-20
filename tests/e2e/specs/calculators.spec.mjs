import { readFile } from "node:fs/promises";
import { expect, test } from "@playwright/test";
import { watchErrors } from "./helpers.mjs";

test("se comparan casos y se exportan con sus supuestos", async ({ page }) => {
  const errors = watchErrors(page);
  await page.goto("/calculadoras");
  const calculate = async (final) => {
    await page.getByLabel("Valor inicial").fill("100");
    await page.getByLabel("Valor final").fill(final);
    await page.getByLabel("Años").fill("2");
    await page.getByRole("button", { name: "Calcular" }).click();
    await page.getByRole("button", { name: "Agregar a la comparación" }).click();
  };
  await calculate("121");
  await calculate("144");
  const panel = page.getByRole("region", { name: "Comparación de casos" });
  await expect(panel.getByRole("row", { name: /Caso 1.*CAGR \(%\): 10\b/ })).toBeVisible();
  await expect(panel.getByRole("row", { name: /Caso 2.*Valor final: 144.*CAGR \(%\): 20\b/ })).toBeVisible();
  const download = page.waitForEvent("download");
  await panel.getByRole("button", { name: "Exportar comparación (CSV)" }).click();
  const csv = await readFile(await (await download).path(), "utf8");
  expect(csv).toContain('"Caso","Calculadora","Valor inicial","Valor final","Años","CAGR (%)","Retorno total (%)"');
  expect(csv).toContain('"Caso 2","CAGR histórico","100","144","2","20","44"');
  await panel.getByRole("button", { name: "Quitar Caso 1" }).click();
  await expect(panel.getByRole("row", { name: /Caso 1/ })).toHaveCount(0);
  expect(errors).toEqual([]);
});
