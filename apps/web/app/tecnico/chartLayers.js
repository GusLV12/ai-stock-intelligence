import { fmtDay, fmtPrice, fmtQty, fmtQuote } from "../lib/api";

// Capas que el usuario enciende o apaga sobre el gráfico (todas salen de sus propios datos).
export const LAYERS = [
  ["trades", "Compras y ventas"],
  ["income", "Dividendos y splits"],
  ["notes", "Notas y tesis"],
  ["cost", "Tu costo promedio"],
  ["fairValue", "Fair Value"],
];
export const DEFAULT_LAYERS = Object.fromEntries(LAYERS.map(([key]) => [key, true]));

// Forma y lugar de cada marca. La letra repite el significado para no depender solo del color.
const MARKS = {
  BUY: { position: "belowBar", shape: "arrowUp", color: "up", text: "C" },
  SELL: { position: "aboveBar", shape: "arrowDown", color: "down", text: "V" },
  DIVIDEND: { position: "belowBar", shape: "circle", color: "c", text: "D" },
  SPLIT: { position: "aboveBar", shape: "square", color: "b", text: "S" },
  THESIS: { position: "belowBar", shape: "square", color: "a", text: "T" },
  NOTE: { position: "aboveBar", shape: "circle", color: "a", text: "N" },
};

/** Primera vela en o después de la fecha (un evento en fin de semana cae en la siguiente sesión; en velas
 *  semanales o mensuales, `time` es el último día del periodo y `start` el primero). */
export function snapper(candles) {
  const times = (candles ?? []).map((c) => c.time);
  const first = candles?.[0]?.start ?? times[0];
  return (day) => {
    if (!times.length || day < first || day > times[times.length - 1]) return null;
    let lo = 0;
    let hi = times.length - 1;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (times[mid] < day) lo = mid + 1;
      else hi = mid;
    }
    return times[lo];
  };
}

export const FIB_RATIOS = [0, 0.236, 0.382, 0.5, 0.618, 0.786, 1];

/** Niveles de retroceso entre dos puntos en orden de fecha: 0% en el más reciente y 100% en el anterior. */
export function fibLevels([start, end]) {
  const from = Number(start.price);
  const to = Number(end.price);
  return FIB_RATIOS.map((ratio) => ({ ratio, price: to - (to - from) * ratio }));
}

export const DRAWING_NAMES = { horizontal: "Nivel", fib: "Fibonacci", trend: "Tendencia", ray: "Rayo", channel: "Canal", projection: "Proyección", brush: "Pincel", pattern: "Patrón" };

/**
 * Patrones que traza el usuario: qué punto se pide en cada clic y la letra que lleva en el gráfico. La app solo los
 * dibuja; no los reconoce ni saca conclusiones. Los puntos de cada uno se validan en explorer_api.py (PATTERN_POINTS).
 */
export const PATTERNS = {
  head_shoulders: { name: "Hombro-cabeza-hombro", neckline: [2, 4], points: [["inicio", ""], ["hombro izquierdo", "H"], ["primer punto del cuello", ""], ["cabeza", "C"], ["segundo punto del cuello", ""], ["hombro derecho", "H"], ["final", ""]] },
  double: { name: "Doble techo o suelo", points: [["inicio", ""], ["primer extremo", "1"], ["punto intermedio", ""], ["segundo extremo", "2"], ["final", ""]] },
  abcd: { name: "ABCD", points: ["A", "B", "C", "D"].map((x) => [`punto ${x}`, x]) },
  xabcd: { name: "XABCD", points: ["X", "A", "B", "C", "D"].map((x) => [`punto ${x}`, x]) },
  elliott: { name: "Ondas de Elliott (0 a 5)", points: ["0", "1", "2", "3", "4", "5"].map((x) => [`punto ${x}`, x]) },
};

/** Líneas y letras de un patrón, también a medio trazar. Si dos puntos caen en la misma vela no se puede dibujar. */
export function patternShape({ text, points }, candles) {
  const pattern = PATTERNS[text];
  const snap = snapper(candles);
  const path = points.map((point) => ({ time: snap(point.time), value: Number(point.price) }));
  if (!pattern || path.some((point, i) => !point.time || (i > 0 && point.time <= path[i - 1].time))) return null;
  const [from, to] = pattern.neckline ?? [];
  const labels = path.map((point, i) => {
    const beside = path[i - 1] ?? path[i + 1];
    return { ...point, text: pattern.points[i][1], top: !beside || point.value >= beside.value };
  });
  return { path, neckline: path[to] ? [path[from], path[to]] : null, labels };
}

/** Puntos que pide cada dibujo. */
export const pointsFor = (kind) => ({ horizontal: 1, note: 1, text: 1, channel: 3, projection: 3 }[kind] ?? 2);

/**
 * Segmentos de un rayo o de un canal, medidos en velas (como los dibuja el gráfico). El rayo sigue la misma
 * pendiente hasta la última vela; el canal repite la línea base a la altura del tercer punto. Es geometría sobre
 * tus puntos, no una proyección del precio.
 */
export function drawingSegments({ kind, points }, candles) {
  const snap = snapper(candles);
  const index = new Map((candles ?? []).map((c, i) => [c.time, i]));
  const at = points.map((point) => ({ i: index.get(snap(point.time)), price: Number(point.price) }));
  const [a, b, c] = at;
  if (at.some((point) => point.i === undefined) || a.i === b.i) return [];
  const value = (i) => a.price + ((b.price - a.price) / (b.i - a.i)) * (i - a.i);
  const segment = (from, to, shift = 0) => [from, to].map((i) => ({ time: candles[i].time, value: value(i) + shift }));
  if (kind === "ray") return [segment(a.i, candles.length - 1)];
  return [segment(a.i, b.i), segment(a.i, b.i, c.price - value(c.i))];
}

/** Fechas de las velas que aún no existen: días hábiles, semanas o fines de mes. No descuenta festivos. */
function futureTimes(last, count, interval) {
  const [year, month] = last.split("-").map(Number);
  const iso = (ms) => new Date(ms).toISOString().slice(0, 10);
  if (interval === "m") return Array.from({ length: count }, (_, i) => iso(Date.UTC(year, month + 1 + i, 0)));
  const out = [];
  for (let t = Date.parse(last); out.length < count;) {
    t += (interval === "w" ? 7 : 1) * 86_400_000;
    if (interval === "w" || new Date(t).getUTCDay() % 6) out.push(iso(t));
  }
  return out;
}

/**
 * Movimiento medido: el cambio entre los dos primeros puntos, repetido desde el tercero en las mismas velas.
 * `ahead` son las velas futuras que ocupa. Es un escenario hipotético, no una predicción.
 */
export function projectionPath({ points }, candles, interval = "d") {
  const snap = snapper(candles);
  const index = new Map((candles ?? []).map((c, i) => [c.time, i]));
  const at = points.map((point) => index.get(snap(point.time)));
  if (at.some((i) => i === undefined) || at[0] === at[1]) return null;
  const [from, to, start] = points.map((point) => Number(point.price));
  const bars = at[1] - at[0];
  const last = candles.length - 1;
  const ahead = Math.max(0, at[2] + bars - last);
  const future = futureTimes(candles[last].time, ahead, interval);
  // Cada vela lleva su punto: sin ellas el gráfico juntaría las fechas que faltan.
  const path = Array.from({ length: bars + 1 }, (_, n) => {
    const i = at[2] + n;
    return { time: i <= last ? candles[i].time : future[i - last - 1], value: start + ((to - from) * n) / bars };
  });
  return { move: [{ time: candles[at[0]].time, value: from }, { time: candles[at[1]].time, value: to }], path, bars, ahead };
}

export function describeProjection(drawing, candles, interval) {
  const p = projectionPath(drawing, candles, interval);
  if (!p) return null;
  const change = p.move[1].value - p.move[0].value;
  const end = p.path[p.path.length - 1];
  return `Proyección: repetir el cambio de ${change < 0 ? "−" : "+"}${fmtPrice(Math.abs(change))} en ${p.bars} ${p.bars === 1 ? "vela" : "velas"} desde ${fmtPrice(p.path[0].value)} llevaría a ${fmtPrice(end.value)} hacia el ${fmtDay(end.time)}. Es un escenario hipotético, no una predicción.`;
}

/** Trazo a mano alzada. Va en su propia capa porque puede volver atrás, algo que una serie del gráfico no admite. */
export class BrushStroke {
  constructor(points, color) {
    this.points = points;
    this.color = color;
    this.views = [{ renderer: () => ({ draw: (target) => this.draw(target) }) }];
  }

  attached({ chart, series, requestUpdate }) {
    this.chart = chart;
    this.series = series;
    this.requestUpdate = requestUpdate;
  }

  paneViews() { return this.views; }

  add(point) {
    this.points.push(point);
    this.requestUpdate?.();
  }

  draw(target) {
    const scale = this.chart.timeScale();
    const at = this.points
      .map((point) => [scale.timeToCoordinate(point.time), this.series.priceToCoordinate(Number(point.price))])
      .filter(([x, y]) => x != null && y != null);
    if (at.length < 2) return;
    target.useMediaCoordinateSpace(({ context }) => {
      context.strokeStyle = this.color;
      context.lineWidth = 2;
      context.lineJoin = "round";
      context.lineCap = "round";
      context.beginPath();
      context.moveTo(...at[0]);
      for (const point of at.slice(1)) context.lineTo(...point);
      context.stroke();
    });
  }
}

export const MAX_BRUSH_POINTS = 300; // el mismo tope que valida el servidor
/** Un trazo muy largo se aligera de forma pareja y conserva sus extremos. */
export function thinStroke(points) {
  if (points.length <= MAX_BRUSH_POINTS) return points;
  const step = (points.length - 1) / (MAX_BRUSH_POINTS - 1);
  return Array.from({ length: MAX_BRUSH_POINTS }, (_, i) => points[Math.round(i * step)]);
}

/** Del primer punto elegido al segundo: cambio de precio, porcentaje, velas y días naturales. */
export function describeMeasure([a, b], candles) {
  const from = Number(a.price);
  const to = Number(b.price);
  const change = to - from;
  const sign = change > 0 ? "+" : change < 0 ? "−" : "";
  const position = (day) => candles.findIndex((c) => c.time >= day);
  const bars = Math.abs(position(b.time) - position(a.time));
  const days = Math.round(Math.abs(Date.parse(b.time) - Date.parse(a.time)) / 86_400_000);
  const percent = from ? ` (${sign}${Math.abs((change / from) * 100).toFixed(2)}%)` : "";
  return `De ${fmtPrice(from)} el ${fmtDay(a.time)} a ${fmtPrice(to)} el ${fmtDay(b.time)}: ${sign}${fmtPrice(Math.abs(change))}${percent}, ${bars} ${bars === 1 ? "vela" : "velas"}, ${days} ${days === 1 ? "día" : "días"}.`;
}

/** Todo lo que se dibuja a partir de tus datos: marcas por vela, líneas de precio y el texto de cada día. */
export function buildLayers({ events, drawings, candles, currency, layers, palette: p }) {
  const snap = snapper(candles);
  const items = [];
  if (events && layers.trades) {
    for (const t of events.trades) {
      const verb = t.side === "BUY" ? "Compra" : "Venta";
      items.push({ day: t.date, type: t.side, text: `${verb} de ${fmtQty(t.quantity)} a ${fmtQuote(t.price, t.currency)} ${t.currency} · ${t.account}${t.historical ? " (PDF; no sumada al libro)" : t.estimated ? " (estimada)" : ""}` });
    }
  }
  if (events && layers.income) {
    for (const d of events.dividends) {
      const what = d.kind === "DIVIDEND" ? "Dividendo" : "Retención";
      items.push({ day: d.date, type: d.kind === "DIVIDEND" ? "DIVIDEND" : null, text: `${what} de ${fmtQuote(d.amount, d.currency)} ${d.currency} · ${d.account}` });
    }
    for (const s of events.splits) items.push({ day: s.date, type: "SPLIT", text: `Split ×${fmtQty(s.ratio)} · ${s.account}` });
  }
  if (layers.notes) {
    for (const t of events?.theses ?? []) items.push({ day: t.date, type: "THESIS", text: `Tesis: ${t.title}${t.price ? ` (precio ${fmtQuote(t.price, currency)})` : ""}` });
    for (const n of drawings.filter((d) => d.kind === "note")) items.push({ day: n.points[0].time, type: "NOTE", text: `Nota: ${n.text}` });
  }

  const byTime = new Map();
  const counts = new Map();
  const first = candles?.[0]?.start ?? candles?.[0]?.time;
  let before = 0;
  let after = 0;
  for (const item of items) {
    const time = snap(item.day);
    if (!time) { if (first && item.day < first) before += 1; else after += 1; continue; }
    const shifted = time !== item.day ? ` (registrado el ${fmtDay(item.day)})` : "";
    byTime.set(time, [...(byTime.get(time) ?? []), `${item.text}${shifted}`]);
    if (item.type) counts.set(`${time}|${item.type}`, (counts.get(`${time}|${item.type}`) ?? 0) + 1);
  }
  const markers = [...counts.entries()]
    .map(([key, n]) => {
      const [time, type] = key.split("|");
      const m = MARKS[type];
      return { time, position: m.position, shape: m.shape, color: p[m.color], text: n > 1 ? `${m.text}×${n}` : m.text };
    })
    .sort((a, b) => (a.time < b.time ? -1 : a.time > b.time ? 1 : 0));

  const priceLines = [];
  const notes = [];
  const position = events?.position;
  if (layers.cost && position?.average_cost != null) {
    priceLines.push({ price: Number(position.average_cost), color: p.b, lineWidth: 1, lineStyle: 2, title: "Tu costo" });
  }
  const fv = events?.fair_value;
  if (layers.fairValue && fv?.evaluable) {
    if (fv.currency && currency && fv.currency !== currency) {
      notes.push(`Tu Fair Value está en ${fv.currency} y el gráfico en ${currency}: no se dibuja para no mezclar monedas.`);
    } else {
      if (fv.central_value) priceLines.push({ price: Number(fv.central_value), color: p.a, lineWidth: 2, lineStyle: 0, title: "Fair Value" });
      if (fv.low) priceLines.push({ price: Number(fv.low), color: p.a, lineWidth: 1, lineStyle: 1, title: "FV bajo" });
      if (fv.high) priceLines.push({ price: Number(fv.high), color: p.a, lineWidth: 1, lineStyle: 1, title: "FV alto" });
    }
  }
  const many = (n, one, other) => `${n} ${n === 1 ? one : other}`;
  if (before) notes.push(`${many(before, "evento es anterior", "eventos son anteriores")} al primer cierre guardado: no caben en el gráfico.`);
  if (after) notes.push(`${many(after, "evento es posterior", "eventos son posteriores")} al último cierre: aparecerá${after === 1 ? "" : "n"} al actualizar los precios.`);
  return { markers, priceLines, byTime, notes, listed: [...byTime.entries()].sort(([a], [b]) => (a < b ? 1 : -1)) };
}

/** Una línea por dato, con su origen: lo que el gráfico solo muestra con líneas y marcas. */
export function describeEvents(events) {
  if (!events) return [];
  const lines = [];
  const { position: pos, fair_value: fv } = events;
  if (pos) lines.push(`Tu costo promedio: ${pos.average_cost == null ? "no disponible" : `${fmtQuote(pos.average_cost, pos.currency)} ${pos.currency}`} por ${fmtQty(pos.quantity)} títulos${pos.accounts > 1 ? ` en ${pos.accounts} cuentas` : ""}, del ${pos.source ?? "libro contable"}${pos.report_as_of ? ` (reporte ${fmtDay(pos.report_as_of)})` : ""}${pos.split_ratio ? ", ajustado por un split posterior" : ""}.`);
  if (!fv) lines.push("Sin Fair Value guardado para esta emisora: calcúlalo en Fair Value para verlo aquí.");
  else if (!fv.evaluable) lines.push(`Tu última valuación (${fmtDay(fv.created_at)}) no fue evaluable: no hay Fair Value que dibujar.`);
  else {
    const range = fv.low && fv.high ? `, rango ${fmtQuote(fv.low, fv.currency)} a ${fmtQuote(fv.high, fv.currency)}` : "";
    const central = fv.central_value ? `${fmtQuote(fv.central_value, fv.currency)} ${fv.currency ?? ""}`.trim() : "sin valor central (los métodos difieren mucho)";
    lines.push(`Fair Value: ${central}${range}. Valuación${fv.label ? ` «${fv.label}»` : ""} del ${fmtDay(fv.created_at)}${fv.split_ratio ? "; ajustada por un split posterior" : ""}; es una estimación con tus supuestos, no una recomendación.`);
  }
  const buys = events.trades.filter((t) => t.side === "BUY").length;
  const sells = events.trades.length - buys;
  if (events.trades.length) lines.push(`${buys} ${buys === 1 ? "compra" : "compras"} y ${sells} ${sells === 1 ? "venta" : "ventas"} ${events.trades.some((t) => t.historical) ? "en el libro o documentadas en PDF" : "en el libro contable"}${events.reversed_excluded ? `; ${events.reversed_excluded} revertidos no se muestran` : ""}.`);
  return lines;
}
