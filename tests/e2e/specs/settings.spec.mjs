import { expect, test } from "@playwright/test";
import { DEMO_PASS } from "../playwright.config.mjs";
import { watchErrors } from "./helpers.mjs";

const backup = (last, stale) => ({ available: true, where: "Desktop", count: last ? 1 : 0, last, stale, outside: { last: null, drives: [] } });

test("respaldos: Portafolio avisa si falta y Ajustes lo crea", async ({ page }) => {
  const errors = watchErrors(page);
  let status = backup(null, true);
  let fail = true;
  await page.route("**/api/v1/settings/backup", (route) => {
    if (route.request().method() === "GET") return route.fulfill({ json: status });
    if (fail) return route.fulfill({ status: 400, json: { detail: "No se pudo crear el respaldo." } });
    status = backup(new Date().toISOString(), false);
    return route.fulfill({ status: 201, json: { ...status, name: "db-2026-12-25_120000-manual.sqlite3" } });
  });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  await expect(page.getByText("No hay ningún respaldo en la carpeta «backups» de tu Escritorio.")).toBeVisible();
  await page.getByRole("link", { name: "Respaldar en Ajustes" }).click();
  const card = page.getByRole("region", { name: "Respaldos" });
  await expect(card).toContainText("No hay ningún respaldo");
  await card.getByRole("button", { name: "Respaldar ahora" }).click();
  await expect(card.getByRole("alert")).toContainText("No se pudo crear el respaldo.");
  fail = false;
  await card.getByRole("button", { name: "Respaldar ahora" }).click();
  await expect(card.getByRole("status")).toContainText("db-2026-12-25_120000-manual.sqlite3");
  await expect(card).toContainText("Último respaldo:");
  await expect(card.getByRole("alert")).toHaveCount(0);
  expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Mi portafolio" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Respaldar en Ajustes" })).toHaveCount(0);
  expect(errors.filter((e) => !/400/.test(e))).toEqual([]);
});

test("respaldos: copiar a otra unidad y volver a buscarla", async ({ page }) => {
  const errors = watchErrors(page);
  const status = backup("2026-01-05T10:00:00Z", false);
  const sent = [];
  await page.route("**/api/v1/settings/backup", (route) => {
    if (route.request().method() === "GET") return route.fulfill({ json: status });
    sent.push(route.request().postDataJSON());
    status.outside = { last: "2026-01-06T10:00:00Z", drives: [{ drive: "E", free_bytes: 180e9, last: "2026-01-06T10:00:00Z" }] };
    return route.fulfill({ status: 201, json: { ...status, name: "db-2026-01-06_100000-fuera.sqlite3" } });
  });
  await page.goto("/ajustes");
  const card = page.getByRole("region", { name: "Respaldos" });
  await expect(card).toContainText("No hay otra unidad conectada.");
  await expect(card).toContainText("Todavía no has hecho ninguna desde aquí.");
  status.outside = { last: null, drives: [{ drive: "E", free_bytes: 180e9, last: null }] };
  await card.getByRole("button", { name: "Buscar unidades" }).click();
  await expect(card).toContainText("180 GB libres · sin copias de la app");
  await card.getByRole("button", { name: "Copiar a E:" }).click();
  await expect(card.getByRole("status")).toContainText("E:\\backups: db-2026-01-06_100000-fuera.sqlite3");
  await expect(card).toContainText("La última se hizo el");
  expect(sent).toEqual([{ drive: "E" }]);
  for (const width of [320, 390, 1280]) {
    await page.setViewportSize({ width, height: 900 });
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
    if (process.env.VER) await card.screenshot({ path: `${process.env.VER}/fuera${width}.png` });
  }
  expect(errors).toEqual([]);
});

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

test("ajustes: cambiar proveedor y modelo sin tocar el .env", async ({ page }, testInfo) => {
  const errors = watchErrors(page);
  await page.goto("/ajustes");
  const yahoo = page.getByRole("row", { name: /Precios: Yahoo/ });
  await expect(yahoo).toContainText("Activado");
  await page.getByText("Cambiar proveedores y modelo").click();
  const form = page.getByRole("form", { name: "Cambiar proveedores y modelo" });
  await form.getByLabel("Modelo de Ollama").fill("qwen3:480b-cloud");
  await form.getByRole("button", { name: "Guardar cambios" }).click();
  await expect(page.getByText("Ese modelo se ejecuta en la nube", { exact: false })).toBeVisible();
  await form.getByLabel("Modelo de Ollama").fill("qwen3:4b");
  await form.getByLabel("Usar Yahoo (no oficial)").uncheck();
  await form.getByRole("button", { name: "Guardar cambios" }).click();
  await expect(page.getByText("Cambios guardados. Ya se aplican.")).toBeVisible();
  await expect(yahoo).toContainText("Desactivado");
  await expect(page.getByRole("row", { name: /Asistente local/ })).toContainText("qwen3:4b");
  await page.screenshot({ path: testInfo.outputPath("preferencias.png"), fullPage: true });
  await form.getByRole("button", { name: "Volver a los valores de .env" }).click();
  await expect(yahoo).toContainText("Activado");
  await expect(form.getByRole("button", { name: "Volver a los valores de .env" })).toHaveCount(0);
  // El modelo en la nube responde 400 a propósito.
  expect(errors.filter((e) => !/400/.test(e))).toEqual([]);
});
