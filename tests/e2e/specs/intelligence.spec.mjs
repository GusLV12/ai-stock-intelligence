import { expect, test } from "@playwright/test";

test("guía, exposición y secciones con teclado y movimiento reducido", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/inteligencia");
  await expect(page.getByRole("heading", { name: "¿Para qué sirve esta vista?" })).toBeVisible();
  await expect(page.getByText("Los escenarios son hipotéticos", { exact: false })).toBeVisible();
  const exposure = page.getByRole("tab", { name: "Exposición" });
  await expect(exposure).toHaveAttribute("aria-selected", "true");
  await expect(page.getByRole("table", { name: "Por emisora" })).toBeVisible();
  await expect(page.getByRole("table", { name: "Por clase de activo" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "¿Para qué sirve la política?" })).toBeVisible();
  await expect(page.getByText("Los porcentajes que dejes vacíos", { exact: false })).toBeVisible();
  await page.getByText("Fuentes y antigüedad de los datos").click();
  await expect(page.getByText("Efectivo reportado")).toBeVisible();
  await page.getByLabel("Máximo por clase").fill("ETF:");
  await page.getByRole("button", { name: "Guardar política" }).click();
  await expect(page.getByText("Usa pares únicos", { exact: false })).toBeVisible();
  await exposure.focus();
  await page.keyboard.press("ArrowRight");
  await expect(page.getByRole("tab", { name: "Rebalanceo" })).toBeFocused();
  await expect(page.getByRole("button", { name: "Calcular propuesta" })).toBeVisible();
  await page.getByLabel("Objetivos (%)").fill("AAA:40, BBB:");
  await page.getByRole("button", { name: "Calcular propuesta" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "Usa pares únicos" })).toBeVisible();
  await page.getByRole("tab", { name: "Rebalanceo" }).focus();
  await page.keyboard.press("ArrowRight");
  await expect(page.getByRole("tab", { name: "Escenarios" })).toHaveAttribute("aria-selected", "true");
  await page.getByRole("tab", { name: "Riesgo histórico" }).click();
  await expect(page.getByLabel("Ventana (días)")).toBeVisible();
  await page.getByRole("tab", { name: "Tesis" }).click();
  await expect(page.getByRole("button", { name: "Guardar tesis" })).toBeVisible();
});

test("un shock a medias se avisa y la tesis se guarda con su emisora y en español", async ({ page }) => {
  await page.goto("/inteligencia");
  await page.getByRole("tab", { name: "Escenarios" }).click();
  await page.getByLabel("USD/MXN (%)").fill("5");
  await page.getByLabel("Shock propio: objetivo").fill("AAA");
  await page.getByRole("button", { name: "Simular" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "indica el objetivo y su variación" })).toBeVisible();

  await page.getByRole("tab", { name: "Tesis" }).click();
  await page.getByLabel("Título").fill("Tesis e2e");
  await page.getByLabel("Emisora (opcional)").selectOption({ label: await page.getByLabel("Emisora (opcional)").locator("option").nth(1).innerText() });
  await page.getByLabel("Tesis", { exact: true }).last().fill("Porque sí");
  await page.getByLabel("Riesgos").fill("Alguno");
  await page.getByLabel("Qué la invalidaría").fill("Algo");
  await page.getByRole("button", { name: "Guardar tesis" }).click();
  await expect(page.getByRole("row", { name: /Tesis e2e Abierta Largo plazo 0/ })).toBeVisible();
  await page.getByRole("row", { name: /Tesis e2e/ }).getByRole("button", { name: "Abrir" }).click();
  await page.getByPlaceholder("Seguimiento").fill("Sigue igual");
  await page.getByPlaceholder("Seguimiento").press("Enter");
  await expect(page.getByText("Abierta: Sigue igual")).toBeVisible();
});
