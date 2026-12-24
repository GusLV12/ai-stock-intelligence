import { expect, test } from "@playwright/test";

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
  await expect.poll(bar).toBe("#0b0c12");
  await page.reload();
  await expect.poll(bar).toBe("#0b0c12");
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
