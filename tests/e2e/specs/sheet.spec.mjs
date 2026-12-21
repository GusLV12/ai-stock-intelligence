import { expect, test } from "@playwright/test";
import { watchErrors } from "./helpers.mjs";

test("desde el portafolio se abre la ficha de una acción", async ({ page }) => {
  const errors = watchErrors(page);
  await page.goto("/");
  const link = page.getByRole("table").getByRole("link", { name: "AAA", exact: true });
  const ticker = "AAA";
  await link.click();
  await expect(page).toHaveURL(new RegExp(`/accion/${ticker}$`));
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(ticker);
  for (const name of ["Tu posición", "Precio y señales", "Múltiplos", "Valuaciones y tesis", "Tus movimientos"]) {
    await expect(page.getByRole("heading", { name })).toBeVisible();
  }
  await expect(page.getByRole("img", { name: "Precio de cierre del último año" })).toBeVisible();
  const multiples = page.getByRole("region", { name: "Múltiplos" });
  for (const name of ["P/E", "P/B", "ROE (%)"]) { // con estados cargados, ninguno sale vacío
    await expect(multiples.locator("div", { has: page.getByText(name, { exact: true }) }).locator("dd")).toHaveText(/\d/);
  }
  expect(errors).toEqual([]);
});
