import { createHmac } from "node:crypto";
import { expect, test } from "@playwright/test";
import { DEMO_PASS, DEMO_USER, STATE } from "../playwright.config.mjs";
import { loginWithForm as login, watchErrors } from "./helpers.mjs";

/** Código TOTP como el que daría una app de autenticación. */
function totp(secret, seconds) {
  const bits = [...secret].map((c) => "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567".indexOf(c).toString(2).padStart(5, "0")).join("");
  const counter = Buffer.alloc(8);
  counter.writeBigUInt64BE(BigInt(Math.floor(seconds / 30)));
  const hash = createHmac("sha1", Buffer.from(bits.match(/.{8}/g).map((b) => parseInt(b, 2)))).update(counter).digest();
  return String((hash.readUInt32BE(hash[19] & 15) & 0x7fffffff) % 1_000_000).padStart(6, "0");
}

test("sin sesión no se ve el portafolio", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Mi portafolio" })).toHaveCount(0);
  await expect(page.getByLabel("Usuario")).toBeVisible();
});

test("credenciales incorrectas muestran un error y no entran", async ({ page }) => {
  await page.goto("/login");
  await page.getByLabel("Usuario").fill("demo");
  await page.getByLabel("Contraseña").fill("incorrecta");
  await page.getByRole("button", { name: "Entrar" }).click();
  await expect(page.getByRole("alert")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Mi portafolio" })).toHaveCount(0);
});

test("inicia y cierra sesión", async ({ page }) => {
  await login(page);
  await page.getByRole("button", { name: "Cerrar sesión" }).click();
  await expect(page.getByLabel("Usuario")).toBeVisible();
  await page.goto("/paper");
  await expect(page.getByRole("heading", { name: "Paper trading" })).toHaveCount(0);
});

// Va al final: cierra la sesión guardada que usan las demás pruebas.
test.describe("segundo factor", () => {
  test.use({ storageState: STATE });

  test("se activa, se pide al entrar y se desactiva con un código de recuperación", async ({ page }, testInfo) => {
    const errors = watchErrors(page);
    await page.setViewportSize({ width: 375, height: 812 });
    await page.goto("/ajustes");
    const card = page.getByRole("region", { name: "Segundo factor" });
    await expect(card).toContainText("Desactivado");
    await card.getByText("Activar", { exact: true }).click();
    await card.getByLabel("Tu contraseña").fill(DEMO_PASS);
    await card.getByRole("button", { name: "Generar clave" }).click();
    const secret = (await card.locator("code").textContent()).replaceAll(" ", "");
    expect(secret).toMatch(/^[A-Z2-7]{32}$/);
    await card.getByLabel("Código de 6 dígitos").fill(totp(secret, Date.now() / 1000));
    await page.screenshot({ path: testInfo.outputPath("activar.png"), fullPage: true });
    await card.getByRole("button", { name: "Activar segundo factor" }).click();
    await expect(card.getByRole("listitem")).toHaveCount(8);
    const [recovery] = await card.getByRole("listitem").allTextContents();
    await page.screenshot({ path: testInfo.outputPath("codigos.png"), fullPage: true });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await card.getByRole("button", { name: "Ya los guardé" }).click();
    await expect(card.getByText(recovery)).toHaveCount(0);

    await page.context().clearCookies();
    await page.goto("/login");
    await page.getByLabel("Usuario").fill(DEMO_USER);
    await page.getByLabel("Contraseña").fill(DEMO_PASS);
    await page.getByRole("button", { name: "Entrar" }).click();
    const code = page.getByLabel("Código de tu app de autenticación");
    await expect(code).toBeFocused();
    await page.screenshot({ path: testInfo.outputPath("entrar.png") });
    // El del intervalo siguiente: el de ahora ya se gastó al activarlo.
    await code.fill(totp(secret, Date.now() / 1000 + 30));
    await page.getByRole("button", { name: "Entrar" }).click();
    await expect(page.getByRole("heading", { name: "Mi portafolio" })).toBeVisible({ timeout: 30_000 });

    await page.goto("/ajustes");
    await card.getByText("Desactivar", { exact: true }).click();
    await card.getByLabel("Tu contraseña").fill(DEMO_PASS);
    await card.getByLabel("Código").fill(recovery);
    await card.getByRole("button", { name: "Desactivar segundo factor" }).click();
    await expect(card).toContainText("Segundo factor desactivado.");
    expect(errors).toEqual([]);
  });
});
