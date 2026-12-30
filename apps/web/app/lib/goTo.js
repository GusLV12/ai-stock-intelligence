/** Secciones que se pueden abrir desde «Ir a…»: [enlace, nombre, pantalla, otras palabras]. */
const SECTIONS = [
  ["/#attention-title", "Qué revisar hoy", "Portafolio", "avisos pendientes"],
  ["/#positions-title", "Posiciones", "Portafolio", "acciones titulos tabla"],
  ["/?ver=rendimiento#stock-results-title", "Cuánto has ganado con cada acción", "Portafolio", "ganancia perdida resultado"],
  ["/#price-range-title", "Dónde está el precio de cada acción", "Portafolio", "52 semanas maximo minimo recuperar costo"],
  ["/?ver=rendimiento#value-history-title", "Evolución de tus acciones", "Portafolio", "historia sp500 indice rendimiento"],
  ["/?ver=rendimiento#by-year-title", "Año por año", "Portafolio", "anual resumen depositos aportaciones comisiones"],
  ["/?ver=dividendos#dividend-income-title", "Lo que pagan tus acciones", "Portafolio", "dividendos calendario"],
  ["/#watchlist-title", "En seguimiento", "Portafolio", "lista vigilar watchlist"],
  ["/indice#buys-title", "Tus compras contra el índice", "Yo contra el S&P 500", "aciertos sp500 decisiones"],
  ["/informe", "Informe en PDF", "Portafolio", "imprimir reporte"],
  ["/movimientos#broker-costs-title", "Lo que te cobra tu broker", "Movimientos", "comisiones gbm tipo de cambio dolar"],
  ["/ventas#year-end-title", "Antes de cerrar el año", "Ventas", "impuestos perdidas probar una venta sat"],
  ["/ventas#tax-years-title", "Tus ejercicios", "Ventas", "impuestos declaracion sat"],
  ["/ventas#dividend-tax-title", "El 10 % de tus dividendos", "Ventas", "impuestos sat"],
  ["/ventas#tax-classes-title", "Qué regla sigue cada emisora", "Ventas", "impuestos fondos adr sat"],
  ["/ventas#sales-review-title", "Cómo te ha ido al vender", "Ventas", "aciertos balance"],
  ["/tecnico?tab=compare", "Comparar emisoras", "Técnico", "grafica juntas"],
  ["/tecnico?tab=alerts", "Alertas", "Técnico", "avisos precio"],
  ["/tecnico?tab=liquidity", "Liquidez", "Técnico", "volumen"],
  ["/inteligencia?tab=exposure", "Exposición y política", "Inteligencia", "sectores concentracion limites"],
  ["/inteligencia?tab=rebalance", "Repartir una aportación", "Inteligencia", "rebalancear pesos objetivo"],
  ["/inteligencia?tab=shocks", "Caídas del mercado y escenarios", "Inteligencia", "crisis riesgo"],
  ["/inteligencia?tab=trade", "Simular una compra o venta", "Inteligencia", "operacion impacto"],
  ["/inteligencia?tab=risk", "Riesgo histórico", "Inteligencia", "beta volatilidad correlacion"],
  ["/inteligencia?tab=outlook", "Rango posible", "Inteligencia", "futuro escenarios"],
  ["/inteligencia?tab=profile", "Perfil de tus empresas", "Inteligencia", "pais tamaño solidez deuda roic"],
  ["/inteligencia?tab=theses", "Tesis", "Inteligencia", "diario ideas"],
  ["/ajustes#backup-title", "Respaldos", "Ajustes", "copia usb base de datos"],
  ["/ajustes#factor-title", "Segundo factor", "Ajustes", "seguridad codigo"],
  ["/ajustes#mcp-title", "Claves MCP", "Ajustes", "claude codex"],
];
const LIMIT = 12;

export const plainText = (text) => String(text ?? "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().trim();

/** Todas las palabras deben aparecer; gana lo que empieza igual. `null`: no coincide. */
function rank(query, main, rest) {
  const words = query.split(/\s+/), title = plainText(main), all = `${title} ${plainText(rest)}`;
  if (!words.every((w) => all.includes(w))) return null;
  if (title === query) return 0;
  if (title.startsWith(query)) return 1;
  return words.every((w) => title.includes(w)) ? 2 : 3;
}

/** Destinos para lo escrito. Sin texto: tus emisoras y las pantallas. */
export function destinations(text, screens, symbols) {
  const query = plainText(text), byTicker = new Map();
  for (const s of symbols) if (!byTicker.has(s.ticker) || s.held) byTicker.set(s.ticker, s);
  const stock = (s) => ({ key: `s-${s.ticker}`, href: `/accion/${encodeURIComponent(s.ticker)}`, title: s.ticker, sub: s.name, tag: s.held ? "La tienes" : "Emisora" });
  const screen = ([href, label, icon]) => ({ key: href, href, title: label, icon, tag: "Pantalla" });
  if (!query) return [...screens.map(screen), ...[...byTicker.values()].filter((s) => s.held).map(stock)];
  const found = [];
  const add = (score, order, item) => { if (score != null) found.push({ score, order, item }); };
  for (const s of byTicker.values()) add(rank(query, s.ticker, s.name), s.held ? 0 : 2, stock(s));
  for (const s of screens) add(rank(query, s[1], ""), 1, screen(s));
  for (const [href, label, where, words] of SECTIONS) add(rank(query, label, `${where} ${words}`), 1, { key: href, href, title: label, sub: where, tag: "Sección" });
  const out = found.sort((a, b) => a.score - b.score || a.order - b.order || a.item.title.localeCompare(b.item.title, "es")).slice(0, LIMIT).map((f) => f.item);
  const exact = byTicker.get(query.toUpperCase());
  if (exact) out.splice(1, 0, { key: "chart", href: `/tecnico?ticker=${encodeURIComponent(exact.ticker)}`, title: `${exact.ticker} en Técnico`, sub: "Gráfico e indicadores", tag: "Sección" });
  return out;
}

/** Lleva a una sección que puede tardar en cargar. Deja de insistir en cuanto el usuario hace algo. */
export function seek(id) {
  const stopOn = ["wheel", "touchstart", "pointerdown", "keydown"], until = Date.now() + 8000;
  let timer = 0;
  const stop = () => { clearInterval(timer); timer = 0; stopOn.forEach((name) => window.removeEventListener(name, stop)); };
  // En el siguiente turno: si no, la misma tecla o clic que abrió el destino lo detendría.
  setTimeout(() => stopOn.forEach((name) => { if (timer) window.addEventListener(name, stop, { passive: true }); }));
  timer = setInterval(() => {
    const target = document.getElementById(id);
    if (target) target.scrollIntoView({ block: "start", behavior: "instant" });
    if (Date.now() > until) stop();
  }, 200);
  return stop;
}
