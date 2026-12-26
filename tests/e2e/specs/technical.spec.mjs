import { expect, test } from "@playwright/test";
import { login, watchErrors } from "./helpers.mjs";

test("en escritorio los resultados permanecen junto al gráfico", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 900 });
  await login(page);
  await page.goto("/tecnico");
  await expect(page.getByRole("img", { name: "Gráfica de precios con indicadores" })).toBeVisible();
  const results = await page.locator(".technical-results").boundingBox();
  const chart = await page.locator(".technical-chart-area").boundingBox();
  expect(Math.abs(results.y - chart.y)).toBeLessThan(5);
  expect(results.x).toBeGreaterThan(chart.x + chart.width - 1);
  expect(chart.width).toBeGreaterThan(results.width * 2); // el gráfico es lo principal
});

test("el resumen y las señales se leen sin datos crudos", async ({ page }) => {
  await login(page);
  await page.goto("/tecnico");
  const signals = page.getByRole("region", { name: "Señales" });
  await expect(signals.getByRole("listitem")).toHaveCount(8);
  await expect(signals).toContainText(/\d de \d evaluables activas?/);
  // Las que no se pueden evaluar van al final y explican por qué.
  await expect(signals.getByRole("listitem").last()).toContainText("No evaluable");
  await expect(signals.getByRole("listitem").last()).toContainText("Se necesitan 200 velas.");
  const text = await signals.innerText();
  expect(text).not.toMatch(/[[\]]/);
  expect(text).not.toMatch(/\d\.\d{5,}/);
  // La fecha de mercado no se recorre por la zona horaria.
  const bar = await page.evaluate(async () => {
    const [first] = (await (await fetch("/api/v1/technical/symbols")).json()).filter((s) => s.bars > 0);
    return (await (await fetch(`/api/v1/technical/analyze?ticker=${first.ticker}&instrument_id=${first.instrument_id}&days=5000`)).json()).freshness.last_bar;
  });
  await expect(page.locator(".chart-head")).toContainText(`Cierre del ${Number(bar.slice(8, 10))} `);
});

test("no deja crear una alerta hasta que cargan las emisoras", async ({ page }) => {
  await login(page);
  let release;
  const gate = new Promise((resolve) => { release = resolve; });
  await page.route("**/api/v1/technical/symbols", async (route) => { await gate; await route.continue(); });
  await page.goto("/tecnico");
  await page.getByRole("tab", { name: "Alertas" }).click();
  const create = page.getByRole("button", { name: "Crear alerta" });
  await expect(create).toBeDisabled();
  release();
  await expect(create).toBeEnabled();
});

test("las alertas nombran la señal en español y se pueden cancelar", async ({ page }) => {
  await login(page);
  await page.goto("/tecnico");
  await page.getByRole("tab", { name: "Alertas" }).click();
  await page.getByLabel("Tipo").selectOption("SIGNAL");
  await page.locator("select[name=signal_id]").selectOption({ label: "Ruptura de máximo" });
  await page.getByRole("button", { name: "Crear alerta" }).click();
  await expect(page.getByText("Alerta creada.")).toBeVisible();
  const row = page.getByRole("table", { name: "Tus alertas" }).getByRole("row", { name: /Señal: Ruptura de máximo/ }).first();
  await expect(row).toContainText("Activa");
  await row.getByRole("button", { name: /^Cancelar alerta/ }).click();
  await expect(row).toContainText("Cancelada");
});

test("el plan pide solo lo esencial y explica cada límite", async ({ page }) => {
  await login(page);
  await page.goto("/tecnico");
  await page.getByRole("tab", { name: "Plan" }).click();
  await expect(page.getByLabel("Riesgo a asumir")).toBeHidden();
  for (const [label, value] of [["Entrada", "100"], ["Stop", "98"], ["Objetivo", "104"], ["Capital", "10000"]]) await page.getByLabel(label, { exact: true }).fill(value);
  await page.getByText("Costos, riesgo y límites (opcional)").click();
  await page.getByLabel("Posición máx. (%)").fill("10");
  await page.getByRole("button", { name: "Evaluar" }).click();
  await expect(page.getByText(/APROBADA|BLOQUEADA/)).toBeVisible();
  await expect(page.getByText(/^(Cumple|No cumple)$/).first()).toBeVisible();
});

test("filtros y dibujos de Técnico persisten con navegación accesible", async ({ page }, testInfo) => {
  const errors = watchErrors(page);
  await login(page);
  await page.goto("/tecnico");
  await expect(page.getByRole("heading", { name: "Terminal técnica" })).toBeVisible();
  await expect(page.getByText("Filtros técnicos", { exact: true })).toBeVisible();
  await expect(page.getByRole("img", { name: "Gráfica de precios con indicadores" })).toBeVisible();
  await page.getByRole("button", { name: "Buscar emisora" }).click();
  await page.getByLabel("Buscar por símbolo o nombre").fill("AAA");
  await expect(page.getByRole("button", { name: /Agregar a seguimiento AAA/ })).toBeVisible();
  await page.getByRole("button", { name: /Agregar a seguimiento AAA/ }).click();
  await expect(page.getByRole("button", { name: /Quitar de seguimiento AAA/ }).first()).toBeVisible();
  await page.getByRole("button", { name: /Quitar de seguimiento AAA/ }).first().click();
  await page.getByRole("button", { name: "Cerrar buscador" }).click();
  await expect(page.getByRole("button", { name: /AAA.*USD/ })).toBeVisible();
  await page.getByText("Filtros técnicos", { exact: true }).click();
  await page.getByLabel("RSI mínimo").fill("0");
  await page.getByLabel("Volumen promedio mínimo (títulos, 20 sesiones)").fill("1");
  await page.getByRole("button", { name: "Aplicar filtros" }).click();
  await expect(page.getByText("2 activos", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: /AAA.*USD/ })).toBeVisible();
  await page.getByText(/dibujos personales/).click();
  await page.getByText("Introducir puntos con teclado").click();
  await page.getByLabel("Precio inicial").fill("100");
  await page.getByRole("button", { name: "Guardar dibujo" }).click();
  await expect(page.getByText("Dibujo guardado.")).toBeVisible();
  await page.getByRole("button", { name: "3M", exact: true }).click();
  await expect(page.getByRole("button", { name: /^Nivel:/ })).toBeVisible();
  await page.reload();
  await page.getByText(/dibujos personales/).click();
  await expect(page.getByRole("button", { name: /^Nivel:/ })).toBeVisible();
  await page.getByRole("button", { name: /Eliminar dibujo/ }).click();
  await expect(page.getByText("Dibujo eliminado.")).toBeVisible();
  await page.getByRole("button", { name: "Nivel horizontal", exact: true }).click();
  await page.getByRole("img", { name: "Gráfica de precios con indicadores" }).click({ position: { x: 200, y: 90 } });
  await expect(page.getByText("Dibujo guardado.")).toBeVisible();
  await page.getByRole("button", { name: /Eliminar dibujo/ }).click();
  await page.screenshot({ path: testInfo.outputPath("tecnico-escritorio.png"), fullPage: true });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.emulateMedia({ reducedMotion: "reduce" });
  await expect(page.getByRole("heading", { name: "Terminal técnica" })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath("tecnico-movil.png"), fullPage: true });
  expect(errors).toEqual([]);
});

test("en móvil los paneles se pliegan y el gráfico permanece accesible", async ({ page }, testInfo) => {
  const errors = watchErrors(page);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.emulateMedia({ reducedMotion: "reduce" });
  await login(page);
  await page.goto("/tecnico");
  await expect(page.locator("details.technical-results")).not.toHaveAttribute("open", "");
  await expect(page.getByRole("img", { name: "Gráfica de precios con indicadores" })).toBeVisible();
  await page.getByRole("button", { name: "Buscar emisora" }).click();
  await page.getByLabel("Buscar por símbolo o nombre").fill("AAA");
  await expect(page.getByRole("button", { name: /Agregar a seguimiento AAA/ })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("button", { name: "Buscar emisora" })).toBeFocused();
  await page.getByText(/^Explorar emisoras/).click();
  await page.getByText("Filtros técnicos", { exact: true }).click();
  await expect(page.getByLabel("Universo")).toBeVisible();
  await page.getByText("Filtros técnicos", { exact: true }).click();
  await page.screenshot({ path: testInfo.outputPath("tecnico-movil-plegado.png"), fullPage: true });
  expect(errors).toEqual([]);
});

test("tus operaciones, costo, Fair Value y notas aparecen sobre el gráfico", async ({ page }) => {
  const errors = watchErrors(page);
  await login(page);
  const { id, times } = await page.evaluate(async () => {
    const aaa = (await (await fetch("/api/v1/technical/symbols")).json()).find((s) => s.ticker === "AAA");
    const data = await (await fetch(`/api/v1/technical/analyze?ticker=AAA&instrument_id=${aaa.instrument_id}&days=5000`)).json();
    return { id: aaa.instrument_id, times: data.candles.map((c) => c.time) };
  });
  const [buyDay, sellDay] = [times[times.length - 10], times[times.length - 1]];
  // Libro ficticio: los datos reales vienen de /chart-events (probado en el backend).
  await page.route("**/api/v1/technical/chart-events?*", (route) => route.fulfill({
    json: {
      instrument_id: id, currency: "USD", reversed_excluded: 1, splits: [], theses: [],
      trades: [
        { id: "P1", date: buyDay, side: "BUY", quantity: "3", price: "100.5", fees: "0", currency: "USD", account: "GBM", origin: "PDF_COVERED", historical: true, estimated: false },
        { id: "T2", date: sellDay, side: "SELL", quantity: "1", price: "112", fees: "0", currency: "USD", account: "GBM", origin: "MANUAL", estimated: false },
        { id: "T3", date: "2000-01-03", side: "BUY", quantity: "1", price: "1", fees: "0", currency: "USD", account: "GBM", origin: "MANUAL", estimated: false },
      ],
      dividends: [{ id: "C1", date: buyDay, kind: "DIVIDEND", amount: "1.25", currency: "USD", account: "GBM" }],
      position: { quantity: "2", average_cost: "100.5", currency: "USD", accounts: 1, source: "reporte GBM", report_as_of: "2026-11-30T18:00:00Z" },
      fair_value: { id: 1, label: "Base", created_at: "2026-11-30T18:00:00Z", evaluable: true, currency: "USD", central_value: "120", low: "110", high: "130", saved: 1 },
    },
  }));
  await page.goto("/tecnico");
  const mine = page.getByRole("region", { name: "Tus datos sobre el gráfico" });
  await expect(mine).toContainText("Tu costo promedio: $100.50 USD por 2 títulos, del reporte GBM");
  await expect(mine).toContainText("Fair Value: $120.00 USD, rango $110.00 a $130.00. Valuación «Base»");
  await expect(mine).toContainText("2 compras y 1 venta en el libro o documentadas en PDF; 1 revertidos no se muestran.");
  await expect(mine).toContainText("1 evento es anterior al primer cierre guardado");
  // Sin cursor, la leyenda muestra la última vela y lo que pasó ese día.
  await expect(page.locator(".chart-legend")).toContainText("Venta de 1 a $112.00 USD · GBM");
  await mine.getByText(/Eventos en el gráfico/).click();
  const list = mine.locator(".chart-event-list");
  await expect(list.getByRole("listitem")).toHaveCount(2);
  await expect(list).toContainText("Compra de 3 a $100.50 USD · GBM (PDF; no sumada al libro) · Dividendo de $1.25 USD · GBM");
  await page.getByRole("group", { name: "Tus datos en el gráfico" }).getByLabel("Compras y ventas").uncheck();
  await expect(list.getByRole("listitem")).toHaveCount(1);
  await expect(list).not.toContainText("Compra");
  // Nota con teclado: se guarda, se dibuja y se borra.
  await page.getByText(/dibujos personales/).click();
  await page.getByText("Introducir puntos con teclado").click();
  await page.getByLabel("Tipo").selectOption("note");
  await page.locator(".technical-drawing-form").getByLabel("Fecha").fill(buyDay);
  await page.locator(".technical-drawing-form").getByLabel("Qué pasó").fill("Reporte trimestral");
  await page.getByRole("button", { name: "Guardar nota" }).click();
  await expect(page.getByText("Nota guardada.")).toBeVisible();
  await expect(list).toContainText("Nota: Reporte trimestral");
  await expect(page.getByRole("button", { name: /^Nota del .*: Reporte trimestral$/ })).toBeVisible();
  await page.getByRole("button", { name: /Eliminar dibujo/ }).click();
  await expect(page.getByText("Dibujo eliminado.")).toBeVisible();
  await expect(list).not.toContainText("Nota:");
  // Texto en un punto: fecha y precio libres; se guarda, se lista y se borra.
  await page.getByLabel("Tipo").selectOption("text");
  const manual = page.locator(".technical-drawing-form");
  await manual.getByLabel("Fecha").fill(buyDay);
  await manual.getByLabel("Precio", { exact: true }).fill("105.5");
  await manual.getByLabel("Texto", { exact: true }).fill("Zona donde compraría");
  await page.getByRole("button", { name: "Guardar texto" }).click();
  await expect(page.getByText("Texto guardado.")).toBeVisible();
  await expect(page.getByRole("button", { name: /^Texto del .* en \$105\.50: Zona donde compraría$/ })).toBeVisible();
  await page.getByRole("button", { name: /Eliminar dibujo/ }).click();
  await expect(page.getByText("Dibujo eliminado.")).toBeVisible();
  expect(errors).toEqual([]);
});

test("rayo, canal paralelo e indicadores nuevos se dibujan y se guardan", async ({ page }, testInfo) => {
  const errors = watchErrors(page);
  await page.goto("/tecnico");
  const chart = page.getByRole("img", { name: "Gráfica de precios con indicadores" });
  await expect(chart).toBeVisible();
  for (const name of ["Donchian 20", "Estocástico", "ADX", "OBV"]) await page.getByLabel(name, { exact: true }).check();
  await expect(chart).toBeVisible();
  await page.getByText(/dibujos personales/).click();
  await page.getByRole("button", { name: "Canal paralelo", exact: true }).click();
  await chart.click({ position: { x: 150, y: 90 } });
  await expect(page.getByText("Selecciona el segundo punto en otra fecha.")).toBeVisible();
  await page.waitForTimeout(600); // el gráfico descarta un segundo clic a menos de 500 ms (doble clic)
  await chart.click({ position: { x: 400, y: 70 } });
  await expect(page.getByText("Selecciona un punto por donde pase la paralela.")).toBeVisible();
  await page.waitForTimeout(600);
  await chart.click({ position: { x: 300, y: 40 } });
  await expect(page.getByRole("button", { name: /^Canal: .+→.+→/ })).toBeVisible();
  const day = (back) => new Date(Date.now() - back * 86_400_000).toISOString().slice(0, 10);
  await page.getByText("Introducir puntos con teclado").click();
  await page.locator('select[name="kind"]').selectOption("ray");
  await page.getByLabel("Fecha inicial").fill(day(60));
  await page.getByLabel("Precio inicial").fill("100");
  await page.getByLabel("Fecha final").fill(day(30));
  await page.getByLabel("Precio final").fill("105");
  await page.getByRole("button", { name: "Guardar dibujo" }).click();
  await expect(page.getByRole("button", { name: /^Rayo:/ })).toBeVisible();
  await page.getByRole("button", { name: "Semanales" }).click(); // en velas agrupadas también se dibujan
  await expect(chart).toBeVisible();
  await page.getByRole("button", { name: "Diarias" }).click();
  await expect(chart).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath("dibujos.png"), fullPage: true });
  for (let left = 2; left > 0; left -= 1) {
    await page.getByRole("button", { name: /Eliminar dibujo/ }).first().click();
    await expect(page.getByRole("button", { name: /Eliminar dibujo/ })).toHaveCount(left - 1);
  }
  expect(errors).toEqual([]);
});

test("la proyección se rotula como escenario y el pincel guarda el trazo", async ({ page }, testInfo) => {
  const errors = watchErrors(page);
  await page.goto("/tecnico");
  const chart = page.getByRole("img", { name: "Gráfica de precios con indicadores" });
  await expect(chart).toBeVisible();
  await page.getByText(/dibujos personales/).click();
  await page.getByRole("button", { name: "Proyección", exact: true }).click();
  await chart.click({ position: { x: 150, y: 120 } });
  await expect(page.getByText("Selecciona el segundo punto en otra fecha.")).toBeVisible();
  await page.waitForTimeout(600); // el gráfico descarta un segundo clic a menos de 500 ms (doble clic)
  await chart.click({ position: { x: 300, y: 60 } });
  await expect(page.getByText("Selecciona desde dónde se repetiría el movimiento.")).toBeVisible();
  await page.waitForTimeout(600);
  await chart.click({ position: { x: 500, y: 90 } });
  await expect(page.getByRole("button", { name: /^Proyección: .+→.+→/ })).toBeVisible();
  await expect(page.getByText(/^Proyección: repetir el cambio de \+.+escenario hipotético, no una predicción\.$/)).toBeVisible();

  await page.getByRole("button", { name: "Pincel", exact: true }).click();
  await chart.evaluate((node) => node.scrollIntoView({ block: "start" })); // el ratón no desplaza la página por sí solo
  const box = await chart.boundingBox();
  const stroke = async (points) => {
    await page.mouse.move(box.x + points[0][0], box.y + points[0][1]);
    await page.mouse.down();
    for (const [x, y] of points.slice(1)) await page.mouse.move(box.x + x, box.y + y, { steps: 6 });
    await page.mouse.up();
  };
  await stroke([[200, 100]]);
  await expect(page.getByText("El trazo es muy corto", { exact: false })).toBeVisible();
  const saved = page.waitForResponse((r) => r.url().includes("/technical/drawings") && r.request().method() === "POST");
  await stroke([[200, 100], [300, 60], [250, 150]]); // vuelve atrás: el trazo conserva su orden
  const { points } = await (await saved).json();
  const times = points.map((p) => p.time);
  expect(points.length).toBeGreaterThan(5);
  expect(times).not.toEqual([...times].sort());
  await expect(page.getByRole("button", { name: /^Pincel: trazo del/ })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath("proyeccion.png"), fullPage: true });
  for (const name of ["Semanales", "Mensuales", "Diarias"]) {
    await page.getByRole("button", { name }).click();
    await expect(chart).toBeVisible();
  }
  for (let left = 2; left > 0; left -= 1) {
    await page.getByRole("button", { name: /Eliminar dibujo/ }).first().click();
    await expect(page.getByRole("button", { name: /Eliminar dibujo/ })).toHaveCount(left - 1);
  }
  expect(errors).toEqual([]);
});

test("un patrón se traza punto por punto o escribiendo sus fechas", async ({ page }, testInfo) => {
  const errors = watchErrors(page);
  await page.goto("/tecnico");
  const chart = page.getByRole("img", { name: "Gráfica de precios con indicadores" });
  await expect(chart).toBeVisible();
  await page.getByText(/dibujos personales/).click();
  await expect(page.getByText("la app no los reconoce ni predice", { exact: false })).toBeVisible();

  await page.getByRole("button", { name: "Trazar patrón" }).click();
  await expect(page.getByText("Punto 1 de 7: inicio.")).toBeVisible();
  const clicks = [[80, 150], [140, 90], [200, 140], [280, 40], [350, 140], [420, 90], [500, 160]];
  await chart.click({ position: { x: clicks[0][0], y: clicks[0][1] } });
  await expect(page.getByText("Punto 2 de 7: hombro izquierdo.")).toBeVisible();
  await page.waitForTimeout(600); // el gráfico descarta un segundo clic a menos de 500 ms (doble clic)
  await chart.click({ position: { x: 40, y: 90 } }); // hacia atrás no vale, y no se pierde lo trazado
  await expect(page.getByText("Elige una fecha posterior", { exact: false })).toBeVisible();
  const saved = page.waitForResponse((r) => r.url().includes("/technical/drawings") && r.request().method() === "POST");
  for (const [x, y] of clicks.slice(1)) {
    await page.waitForTimeout(600);
    await chart.click({ position: { x, y } });
  }
  const item = await (await saved).json();
  expect(item.text).toBe("head_shoulders");
  expect(item.points).toHaveLength(7);
  await expect(page.getByRole("button", { name: /^Patrón Hombro-cabeza-hombro: del/ })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath("patron.png"), fullPage: true });

  await page.getByRole("combobox", { name: "Patrón" }).selectOption("abcd");
  await page.getByText("Introducir puntos con teclado").click();
  await page.locator('select[name="kind"]').selectOption("pattern");
  for (const [i, day] of [40, 30, 20, 10].entries()) {
    const point = page.getByRole("group", { name: `${i + 1}. punto ${"ABCD"[i]}` });
    await point.getByLabel("Fecha").fill(new Date(Date.now() - day * 86_400_000).toISOString().slice(0, 10));
    await point.getByLabel("Precio").fill(String(100 + i));
  }
  await page.screenshot({ path: testInfo.outputPath("formulario.png"), fullPage: true });
  await page.getByRole("button", { name: "Guardar dibujo" }).click();
  await expect(page.getByRole("button", { name: /^Patrón ABCD: del/ })).toBeVisible();
  for (const name of ["Semanales", "Mensuales", "Diarias"]) {
    await page.getByRole("button", { name }).click();
    await expect(chart).toBeVisible();
  }
  for (let left = 2; left > 0; left -= 1) {
    await page.getByRole("button", { name: /Eliminar dibujo/ }).first().click();
    await expect(page.getByRole("button", { name: /Eliminar dibujo/ })).toHaveCount(left - 1);
  }
  expect(errors).toEqual([]);
});

test("un enlace a Técnico abre la emisora o la pestaña que pide", async ({ page }) => {
  await page.goto("/tecnico?ticker=ccc");
  await expect(page.getByLabel("Emisora", { exact: true }).locator("option:checked")).toHaveText(/^CCC/, { timeout: 30_000 });
  await page.goto("/tecnico?tab=alerts");
  await expect(page.getByRole("tab", { name: "Alertas" })).toHaveAttribute("aria-selected", "true");
  await page.goto("/tecnico?ticker=NOEXISTE&tab=nada"); // lo desconocido no rompe la pantalla
  await expect(page.getByRole("tab", { selected: true })).toHaveText("Diario");
  await expect(page.getByLabel("Emisora", { exact: true }).locator("option:checked")).toHaveText(/^\w+/);
});

test("comparar emisoras: mismo inicio, quitar, avisos y ancho de celular", async ({ page }) => {
  const errors = watchErrors(page);
  const day = (i) => new Date(Date.UTC(2025, 11, 24) + i * 86_400_000).toISOString().slice(0, 10);
  const days = Array.from({ length: 366 }, (_, i) => day(i));
  const curve = (k) => days.map((_, i) => Math.round((Math.sin(i / 30 + k) - Math.sin(k)) * 900 + i * k * 6) / 100);
  const asked = [];
  await page.route("**/api/v1/technical/compare?*", (route) => {
    const query = new URL(route.request().url()).searchParams;
    asked.push(Object.fromEntries(query));
    const names = query.get("tickers").split(",").filter(Boolean);
    const known = names.filter((n) => n !== "ZZZ");
    const row = (ticker, k, index) => ({ ticker, index, provider: index ? null : "YAHOO_UNOFFICIAL", currency: "USD", points: curve(k), change_pct: `${1234.5 + k}`, annual_pct: "-12.34", drawdown_pct: "-45.67" });
    return route.fulfill({ json: {
      days, full: false, starts_late: "BBB", ends_early: "AAA", holes: false, reason: null,
      rows: [...known.map((n, k) => row(n, k, false)), ...(query.get("index") === "1" ? [row("VOO", 1.5, true)] : [])],
      missing: names.includes("ZZZ") ? [{ ticker: "ZZZ", reason: "No la conozco. Búscala en Técnico y carga su historial." }] : [],
    } });
  });
  await page.goto("/tecnico?ticker=AAA&tab=compare");
  const card = page.getByRole("region", { name: "Comparar emisoras" });
  await expect(card.getByRole("row", { name: /VOO/ })).toContainText("S&P 500", { timeout: 30_000 });
  const field = card.getByLabel("Agregar");
  const add = async (value) => { await field.fill(value); await field.press("Enter"); };
  await add("aaa"); // ya está: no se repite
  await add("bbb");
  await expect(card.getByRole("row", { name: /BBB/ })).toBeVisible();
  await expect(card.locator(".data-table tr")).toHaveCount(4); // la gráfica también usa filas
  await add("zzz");
  await expect(card.getByText(/ZZZ: No la conozco/)).toBeVisible();
  await add("ccc");
  await expect(field).toBeDisabled();
  const color = () => card.getByRole("row", { name: /CCC/ }).locator(".compare-key").evaluate((e) => getComputedStyle(e).borderTopColor);
  const before = await color();
  await card.getByRole("button", { name: "Quitar ZZZ" }).click();
  await card.getByRole("button", { name: "Quitar BBB" }).click();
  await expect(card.getByRole("row", { name: /BBB/ })).toHaveCount(0);
  expect(await color()).toBe(before); // quitar una no repinta a las demás
  await add("bbb"); await add("ddd");
  await expect(card.getByRole("row", { name: /DDD/ })).toBeVisible();
  await expect(card.getByText(/empieza con BBB\. Termina con el último cierre de AAA/)).toBeVisible();
  await card.locator(".chartbox").hover({ position: { x: 120, y: 150 } });
  await expect(card.getByRole("columnheader", { name: /^Al \d+/ })).toBeVisible();
  for (const width of [320, 390, 1280]) {
    await page.setViewportSize({ width, height: 900 });
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
    expect(await card.locator(".tablewrap").evaluate((e) => e.scrollWidth - e.clientWidth), `tabla a ${width} px`).toBeLessThanOrEqual(0);
    if (process.env.VER) await card.screenshot({ path: `${process.env.VER}/comparo${width}.png` });
  }
  await card.getByRole("button", { name: "3 años" }).click();
  await card.getByLabel("Con dividendos").uncheck();
  await card.getByLabel("S&P 500").uncheck();
  await expect(card.getByRole("row", { name: /VOO/ })).toHaveCount(0);
  expect(asked.at(-1)).toMatchObject({ period: "3y", dividends: "0", index: "0" });
  expect(errors).toEqual([]);
});

test("comparar sin historial dice qué falta", async ({ page }) => {
  await page.goto("/tecnico?ticker=AAA&tab=compare");
  await expect(page.getByRole("region", { name: "Comparar emisoras" }).getByText(/AAA: Faltan cierres guardados/)).toBeVisible({ timeout: 30_000 });
});

test("poner una alerta de precio desde la ficha y quitarla", async ({ page }) => {
  const errors = watchErrors(page);
  await page.goto("/accion/AAA");
  const card = page.getByRole("region", { name: "Avísame a un precio" });
  const field = card.getByLabel(/^Precio en/);
  const send = card.getByRole("button", { name: "Avisarme" });
  await expect(card.getByText(/El último precio guardado es/)).toBeVisible({ timeout: 30_000 });
  await expect(send).toBeDisabled();
  await card.getByRole("button", { name: "−10 %" }).click();
  await expect(card.getByText(/Te avisará cuando baje a .*−10\.0\d*%/)).toBeVisible();
  await card.getByRole("button", { name: "+5 %" }).click();
  await expect(card.getByText(/Te avisará cuando suba a .*\+[45]\.\d+%/)).toBeVisible();
  for (const bad of ["abc", "-5", "0"]) { await field.fill(bad); await expect(send).toBeDisabled(); }
  await field.fill("0.5");
  await send.click();
  await expect(card.getByRole("status")).toHaveText("Alerta creada.");
  await expect(card.getByText("Cuando baje a $0.50")).toBeVisible();
  await field.fill("0.50"); // la misma no se repite
  await expect(card.getByText("Ya tienes esa alerta.")).toBeVisible();
  await expect(send).toBeDisabled();
  for (const width of [320, 390, 1280]) {
    await page.setViewportSize({ width, height: 900 });
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
    if (process.env.VER) await card.screenshot({ path: `${process.env.VER}/aviso${width}.png` });
  }
  await page.reload();
  await card.getByRole("button", { name: "Quitar la alerta de $0.50" }).click();
  await expect(card.getByText("Cuando baje a $0.50")).toHaveCount(0);
  await page.reload();
  await expect(field).toBeVisible();
  await expect(card.getByRole("button", { name: /Quitar la alerta/ })).toHaveCount(0);
  expect(errors).toEqual([]);
});
