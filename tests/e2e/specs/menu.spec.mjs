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
  await expect(page).toHaveURL(/\/calculadoras$/);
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
