import { expect, test } from "@playwright/test";
import { DEMO_PASS } from "../playwright.config.mjs";
import { watchErrors } from "./helpers.mjs";

test("ajustes: estado sin claves, crear una clave MCP y revocarla", async ({ page }, testInfo) => {
  const errors = watchErrors(page);
  await page.setViewportSize({ width: 1366, height: 900 });
  await page.goto("/ajustes");
  await expect(page.getByRole("row", { name: /Informes financieros: SEC/ })).toBeVisible();
  const mcp = page.getByRole("region", { name: "Claves MCP" });
  await expect(mcp).toContainText("No hay claves.");
  await mcp.getByText("Crear una clave").click();
  await mcp.getByLabel("Nombre").fill("Prueba e2e");
  await mcp.getByRole("group", { name: /Permisos/ }).getByRole("checkbox").first().check();
  await mcp.getByRole("group", { name: /Cuentas/ }).getByRole("checkbox").first().check();
  await mcp.getByLabel("Tu contraseña").fill("incorrecta");
  await mcp.getByRole("button", { name: "Crear clave" }).click();
  await expect(mcp.getByRole("alert")).toContainText("La contraseña no es correcta.");
  await mcp.getByLabel("Tu contraseña").fill(DEMO_PASS);
  await mcp.getByRole("button", { name: "Crear clave" }).click();
  await expect(mcp.locator("code", { hasText: /^asi_.{30,}/ })).toBeVisible();
  await mcp.getByRole("button", { name: "Ya la guardé" }).click();
  await expect(mcp.locator("code", { hasText: /^asi_/ })).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath("ajustes.png"), fullPage: true });
  await mcp.getByRole("button", { name: "Revocar Prueba e2e" }).click();
  await mcp.getByRole("button", { name: "Confirmar" }).click();
  await expect(mcp.getByRole("row", { name: /Prueba e2e/ })).toContainText("Revocada");
  await page.setViewportSize({ width: 375, height: 812 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  // La contraseña equivocada de arriba responde 400 a propósito.
  expect(errors.filter((e) => !/400/.test(e))).toEqual([]);
});
