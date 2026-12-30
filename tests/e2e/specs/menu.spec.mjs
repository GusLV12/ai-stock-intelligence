import { expect, test } from "@playwright/test";
import { watchErrors } from "./helpers.mjs";

test("en el teléfono el menú muestra los nombres y se cierra al navegar", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 });
  await page.goto("/");
  const toggle = page.getByRole("button", { name: "Menú" });
  const link = page.getByRole("link", { name: "Calculadoras" });
  await expect(link).toBeHidden();
  await toggle.click();
  await expect(toggle).toHaveAttribute("aria-expanded", "true");
  await link.click();
  // Si es la primera visita, el servidor de desarrollo compila la página antes de abrirla.
  await expect(page).toHaveURL(/\/calculadoras$/, { timeout: 30_000 });
  await expect(link).toBeHidden();
  await toggle.click();
  await page.keyboard.press("Escape");
  await expect(toggle).toHaveAttribute("aria-expanded", "false");
});

test("una dirección que no existe se explica en español y ofrece volver", async ({ page }) => {
  const response = await page.goto("/no-existe");
  expect(response.status()).toBe(404);
  await expect(page.getByRole("heading", { name: "Esta página no existe" })).toBeVisible();
  await page.getByRole("link", { name: "Ir a Portafolio" }).click();
  await expect(page).toHaveURL(/\/$/);
});

test("si una pantalla falla se avisa en español y se puede reintentar", async ({ page }) => {
  await page.route("**/api/v1/quant/**", (route) => route.fulfill({ json: {} }));
  await page.goto("/quant");
  await expect(page.getByRole("heading", { name: "Esta pantalla no se pudo mostrar" })).toBeVisible();
  await expect(page.getByRole("navigation", { name: "Menú principal" })).toBeVisible();
  await page.unroute("**/api/v1/quant/**");
  await page.getByRole("button", { name: "Reintentar" }).click();
  await expect(page.getByRole("heading", { name: "Nuevo experimento" })).toBeVisible();
});

test("la barra del teléfono sigue el tema elegido, también al recargar", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "light" });
  await page.goto("/calculadoras");
  const bar = () => page.evaluate(() => document.querySelector('meta[name="theme-color"]').content);
  await page.getByRole("button", { name: "Tema: automático" }).click();
  await page.getByRole("button", { name: "Tema: claro" }).click();
  await expect(page.getByRole("button", { name: "Tema: oscuro" })).toBeVisible();
  await expect.poll(bar).toBe("#0b0b0b");
  await page.reload();
  await expect.poll(bar).toBe("#0b0b0b");
  await page.getByRole("button", { name: "Tema: oscuro" }).click();
  await expect(page.locator("#theme-bar")).toHaveCount(0);
});

test("si no se puede cerrar la sesión lo dice en la página", async ({ page }) => {
  await page.route("**/api/v1/auth/logout", (route) => route.fulfill({ status: 500, json: { detail: "Fallo de prueba." } }));
  await page.goto("/calculadoras");
  await page.getByRole("button", { name: "Cerrar sesión" }).click();
  await expect(page.getByText(/No se pudo cerrar la sesión/)).toBeVisible();
  await expect(page).toHaveURL(/\/calculadoras$/);
});

test("«Ir a…» abre emisoras, pantallas y secciones con el teclado", async ({ page }) => {
  const errors = watchErrors(page);
  await page.goto("/calculadoras");
  await page.getByRole("button", { name: "Ir a…" }).waitFor();
  await page.keyboard.press("Control+k");
  const dialog = page.getByRole("dialog", { name: "Ir a" });
  const input = dialog.getByRole("combobox");
  await expect(input).toBeFocused();
  await expect(dialog.getByRole("option", { name: /^Portafolio/ })).toHaveAttribute("aria-selected", "true");
  await expect(dialog.getByRole("option", { name: /AAA.*La tienes/ })).toBeVisible();
  await input.fill("aaa");
  await expect(dialog.getByRole("option").nth(1)).toContainText("AAA en Técnico");
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/accion\/AAA$/, { timeout: 30_000 });
  await expect(dialog).toBeHidden();

  await page.keyboard.press("Control+k");
  await page.setViewportSize({ width: 1280, height: 420 }); // la sección queda fuera si no se desplaza
  await input.fill("ejercicios");
  await expect(dialog.getByRole("option").first()).toContainText("Tus ejercicios");
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/ventas$/, { timeout: 30_000 });
  await expect(page.getByRole("heading", { name: "Tus ejercicios" })).toBeInViewport({ timeout: 15_000 });
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBeGreaterThan(100); // la página crece mientras carga

  await page.keyboard.press("Control+k");
  await input.fill("indice"); // sin acento también encuentra
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("ArrowUp");
  await expect(dialog.getByRole("option", { selected: true })).toContainText("Tus compras contra el índice");
  await input.fill("no existe esto");
  await expect(dialog.getByText(/No encuentro «no existe esto»/)).toBeVisible();
  await page.keyboard.press("Enter"); // no hace nada
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
  expect(errors).toEqual([]);
});

test("«Ir a…» cabe en el celular y funciona sin la lista de emisoras", async ({ page }) => {
  await page.route("**/api/v1/technical/symbols", (route) => route.fulfill({ status: 500, json: { detail: "Fallo de prueba." } }));
  await page.setViewportSize({ width: 320, height: 640 });
  await page.goto("/calculadoras");
  await page.getByRole("button", { name: "Ir a…" }).click();
  const dialog = page.getByRole("dialog", { name: "Ir a" });
  await expect(dialog.getByText(/No se pudieron cargar las emisoras/)).toBeVisible();
  const box = await dialog.boundingBox();
  expect(box.x).toBeGreaterThanOrEqual(0);
  expect(box.x + box.width).toBeLessThanOrEqual(320);
  expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
  if (process.env.VER) await page.screenshot({ path: `${process.env.VER}/ira320.png` });
  await dialog.getByRole("option", { name: /^Movimientos/ }).click();
  await expect(page).toHaveURL(/\/movimientos$/, { timeout: 30_000 });
});

test("ninguna pantalla usa letra de menos de 12 px", async ({ page }) => {
  for (const path of ["/", "/movimientos", "/ventas", "/indice", "/meta", "/screener", "/quant", "/calculadoras"]) {
    await page.goto(path);
    await expect(page.locator("main h1").first()).toBeVisible();
    await page.waitForLoadState("networkidle");
    const small = await page.evaluate(() => [...document.querySelectorAll("main *")]
      .filter((e) => [...e.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim()) && parseFloat(getComputedStyle(e).fontSize) < 12)
      .map((e) => e.textContent.trim().slice(0, 40)));
    expect(small, path).toEqual([]);
  }
});
