import { expect, test } from "@playwright/test";
import { watchErrors } from "./helpers.mjs";

test("desde el portafolio se abre la ficha de una acción", async ({ page }) => {
  const errors = watchErrors(page);
  await page.goto("/");
  const link = page.getByRole("table").getByRole("link", { name: "AAA", exact: true });
  const ticker = "AAA";
  await link.click();
  // El servidor de desarrollo compila la ficha la primera vez que se abre: con la PC ocupada pasa de 5 s.
  await expect(page).toHaveURL(new RegExp(`/accion/${ticker}$`), { timeout: 30_000 });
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

test("los comparables muestran las emisoras del mismo giro y la mediana", async ({ page }) => {
  const errors = watchErrors(page);
  await page.route("**/api/v1/research/sheet?*", async (route) => {
    const response = await route.fetch();
    const data = await response.json();
    const row = (ticker, pe, id) => ({ instrument_id: id, ticker, reason: null, fiscal_year: 2024, stale: false, pe, ps: "2.00" });
    data.comparables = {
      group: "Semiconductores", min_for_median: 3, median: { pe: "20.00" },
      rows: [row("PEERA", "10.00", 901), row("PEERB", "20.00", 902), row("PEERC", "60.00", 903), { instrument_id: 904, ticker: "PEERD", reason: "Sin estados financieros cargados." }],
    };
    await route.fulfill({ response, json: data });
  });
  await page.goto("/accion/AAA");
  const peers = page.getByRole("region", { name: "Comparables" });
  await expect(peers.getByRole("link", { name: "PEERB" })).toBeVisible();
  await expect(peers.getByRole("row", { name: /Mediana sin AAA/ })).toContainText("20.00");
  await expect(peers).toContainText("PEERD (sin estados financieros cargados)");
  await expect(peers).toContainText("No significa".toLowerCase());
  await page.setViewportSize({ width: 375, height: 800 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  expect(errors).toEqual([]);
});
