"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AreaSeries, BarSeries, CandlestickSeries, createChart, createSeriesMarkers, HistogramSeries, LineSeries } from "lightweight-charts";
import { api, ApiError, fmtAge, fmtAmount, fmtDateTime, fmtDay, fmtExact, fmtPrice, fmtQty, fmtQuote, numText as num, plural, providerLabel } from "../lib/api";
import { chartOptions, chartPalette, volumeFormat } from "../lib/chartTheme";
import { useResolvedTheme } from "../lib/theme";
import { MotionPanel } from "../lib/Motion";
import { BrushStroke, buildLayers, describeMeasure, describeProjection, drawingSegments, fibLevels, patternShape, PATTERNS, pointsFor, projectionPath, snapper, thinStroke, DEFAULT_LAYERS, describeEvents, DRAWING_NAMES, LAYERS } from "./chartLayers";
import Compare from "./Compare";
import { ChartHead, Signals } from "./DailySummary";
import Explorer from "./Explorer";
import SymbolSearch from "./SymbolSearch";
import Loading from "../lib/Loading";

const TABS = [["daily", "Diario"], ["intraday", "Intradía"], ["compare", "Comparar"], ["plan", "Plan"], ["alerts", "Alertas"], ["liquidity", "Liquidez"]];
// Mismos nombres que devuelve el análisis (modules/technical/signals.py).
const SIGNALS = {
  breakout: "Ruptura de máximo",
  reclaim_ma: "Recupera la media",
  oversold: "Sobreventa",
  oversold_bounce: "Rebote desde sobreventa",
  trend_up: "Tendencia alcista",
  macd_bull_cross: "Cruce alcista del MACD",
  volume_spike: "Volumen inusual",
  near_level: "Cerca de un nivel",
};
const RANGES = [[22, "1M"], [66, "3M"], [252, "1A"], [0, "Todo"]];
// Cada indicador lleva la muestra del color con que se dibuja.
// Intervalo de las velas: [clave, etiqueta, sesiones por vela, nombre en plural].
const INTERVALS = [["d", "Diarias", 1, "días"], ["w", "Semanales", 4.85, "semanas"], ["m", "Mensuales", 21, "meses"]];
const sessionsPerBar = (interval) => INTERVALS.find(([key]) => key === interval)?.[2] ?? 1;
// Cómo se dibuja el precio. Sin máximos y mínimos solo hay línea o área.
const CHART_TYPES = [["candles", "Velas"], ["bars", "Barras"], ["line", "Línea"], ["area", "Área"]];
const OHLC_TYPES = ["candles", "bars"];
/** Vela de una fecha: la primera que termina ese día o después. */
const barOn = (candles, day) => Math.max(0, candles.findIndex((c) => c.time >= day));
const OVERLAYS = [["sma", "SMA 20", ["b"]], ["ema", "EMA 50/200", ["a", "c"]], ["bollinger", "Bollinger", []], ["donchian", "Donchian 20", []]];
const PANES = [["volume", "Volumen"], ["rsi", "RSI"], ["macd", "MACD"], ["stoch", "Estocástico"], ["adx", "ADX"], ["obv", "OBV"]];

function useGuard() {
  const router = useRouter();
  return useCallback(
    (err) => {
      if (err instanceof ApiError && (err.status === 401 || err.status === 403)) {
        router.replace("/login");
        return true;
      }
      return false;
    },
    [router],
  );
}

const palette = chartPalette;
const NO_LAYERS = {}; // estable: un objeto nuevo en cada render volvería a dibujar el gráfico

const barTime = (time) => (typeof time === "number"
  ? new Date(time * 1000).toLocaleString("es-MX", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23", timeZone: "UTC" }) // ya viene en hora de la bolsa: ver exchangeTime
  : fmtDay(time));

/** Datos de la vela bajo el cursor (o la última) y lo que pasó ese día. */
function ChartLegend({ bar, events, picking }) {
  if (!bar) return null;
  const values = [["A", bar.open], ["Máx", bar.high], ["Mín", bar.low], ["C", bar.close]].filter(([, v]) => v != null);
  return (
    <div className="chart-legend">
      <p>
        <strong>{bar.start && bar.start !== bar.time ? `${fmtDay(bar.start)} – ` : ""}{barTime(bar.time)}</strong>
        {values.map(([label, v]) => <span key={label}><abbr title={{ A: "Apertura", C: "Cierre" }[label]}>{label}</abbr> {fmtPrice(v)}</span>)}
        {bar.volume != null && <span>Vol {fmtQty(bar.volume)}</span>}
        {picking && <em>Haz clic para elegir este punto</em>}
      </p>
      {events?.length > 0 && <ul>{events.map((text) => <li key={text}>{text}</li>)}</ul>}
    </div>
  );
}

/**
 * Gráfica de precio con paneles opcionales y tus anotaciones. Se vuelve a dibujar cuando cambian las opciones,
 * pero conserva el acercamiento mientras sean las mismas velas y el mismo rango elegido.
 */
function PriceChart({ data, overlays, panes, height = 420, drawings = [], selectedDrawing = null, range = 0, onPoint, onStroke, annotations = null, type = "candles", focus = null }) {
  const theme = useResolvedTheme();
  const ref = useRef(null);
  const view = useRef({ candles: null, range: null, focus: null, logical: null, ahead: 0 });
  const onPointRef = useRef(onPoint);
  const onStrokeRef = useRef(onStroke);
  const drawn = useRef(null); // el gráfico vigente, para el pincel
  const brushing = !!onStroke;
  const [hover, setHover] = useState(null);
  useEffect(() => { onPointRef.current = onPoint; onStrokeRef.current = onStroke; }, [onPoint, onStroke]);
  useEffect(() => {
    const box = ref.current;
    if (!box || !data) return undefined;
    const p = palette();
    const chart = createChart(box, {
      ...chartOptions(p, height),
      width: box.clientWidth,
      layout: { ...chartOptions(p).layout, panes: { separatorColor: p.grid } },
      timeScale: { borderColor: p.grid, timeVisible: !!data.intraday },
    });
    const candles = data.candles ?? [];
    let priceSeries;
    if (candles.length && candles[0].open != null && OHLC_TYPES.includes(type)) {
      priceSeries = type === "bars"
        ? chart.addSeries(BarSeries, { upColor: p.up, downColor: p.down, thinBars: false })
        : chart.addSeries(CandlestickSeries, { upColor: p.up, downColor: p.down, borderVisible: false, wickUpColor: p.up, wickDownColor: p.down });
      priceSeries.setData(candles.map(({ time, open, high, low, close }) => ({ time, open, high, low, close })));
    } else if (candles.length) {
      priceSeries = type === "area"
        ? chart.addSeries(AreaSeries, { lineColor: p.a, lineWidth: 2, topColor: p.grid, bottomColor: "transparent" })
        : chart.addSeries(LineSeries, { color: p.a, lineWidth: 2 });
      priceSeries.setData(candles.map((c) => ({ time: c.time, value: c.close })));
    }
    const line = (series, color, opts = {}, pane = 0) => {
      if (series?.length) chart.addSeries(LineSeries, { color, lineWidth: 1, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false, ...opts }, pane).setData(series);
    };
    if (overlays.sma) line(data.series?.sma, p.b);
    if (overlays.ema) { line(data.series?.ema_fast, p.a); line(data.series?.ema_slow, p.c); }
    if (overlays.bollinger) { line(data.series?.bollinger_upper, p.grid, { lineStyle: 2 }); line(data.series?.bollinger_lower, p.grid, { lineStyle: 2 }); }
    if (overlays.donchian) { line(data.series?.donchian_upper, p.c, { lineStyle: 2 }); line(data.series?.donchian_lower, p.c, { lineStyle: 2 }); }
    if (data.vwap) line(data.vwap, p.b, { lineWidth: 2 });
    (data.levelLines ?? []).forEach((lv) => {
      const first = candles[0]?.time;
      const last = candles[candles.length - 1]?.time;
      if (first && last) line([{ time: first, value: lv.price }, { time: last, value: lv.price }], lv.color, { lineStyle: 1 });
    });
    const patternLabels = [];
    let ahead = 0; // velas futuras que ocupan las proyecciones
    const strokeTime = snapper(candles);
    for (const drawing of drawings) {
      const color = drawing.id === selectedDrawing ? p.up : p.b;
      if (drawing.kind === "horizontal" && priceSeries) {
        priceSeries.createPriceLine({ price: Number(drawing.points[0].price), color, lineWidth: 2, lineStyle: 2, axisLabelVisible: true, title: "Nivel personal" });
      } else if (drawing.kind === "fib" && priceSeries) {
        for (const { ratio, price } of fibLevels(drawing.points)) {
          priceSeries.createPriceLine({ price, color, lineWidth: 1, lineStyle: ratio === 0 || ratio === 1 ? 0 : 2, axisLabelVisible: true, title: `Fib ${+(ratio * 100).toFixed(1)}%` });
        }
      } else if (drawing.kind === "projection") {
        const projection = projectionPath(drawing, candles, data.interval);
        if (projection) {
          line(projection.move, color, { lineWidth: 2 });
          line(projection.path, color, { lineWidth: 2, lineStyle: 2, lastValueVisible: true, title: "Escenario" });
          ahead = Math.max(ahead, projection.ahead);
        }
      } else if (drawing.kind === "pattern") {
        const shape = patternShape(drawing, candles);
        if (shape) {
          if (shape.path.length > 1) line(shape.path, color, { lineWidth: 2 });
          if (shape.neckline) line(shape.neckline, color, { lineStyle: 2 });
          // El primer clic de un patrón a medias aún no tiene línea: se marca aunque no lleve letra.
          for (const { time, value, text, top } of shape.labels) {
            if (text || shape.path.length === 1) patternLabels.push({ time, position: top ? "atPriceTop" : "atPriceBottom", price: value, shape: "circle", size: 0.5, color, text });
          }
        }
      } else if (drawing.kind === "brush" && priceSeries) {
        const points = drawing.points.map((point) => ({ time: strokeTime(point.time), price: point.price })).filter((point) => point.time);
        priceSeries.attachPrimitive(new BrushStroke(points, color));
      } else if (drawing.kind === "ray" || drawing.kind === "channel") {
        // Lejos de sus puntos, un rayo aplastaría las velas si contara para la escala.
        for (const segment of drawingSegments(drawing, candles)) if (segment[0].time !== segment[1].time) line(segment, color, { lineWidth: 2, autoscaleInfoProvider: () => null });
      } else if (drawing.kind === "trend") {
        // En velas agrupadas, cada punto va a la vela que contiene su fecha; si ambos caen en la misma no hay línea.
        const snap = data.interval && data.interval !== "d" ? snapper(candles) : null;
        const points = drawing.points.map((point) => ({ time: snap ? snap(point.time) : point.time, value: Number(point.price) })).sort((a, b) => (a.time < b.time ? -1 : 1));
        if (points.every((point) => point.time) && points[0].time !== points[1]?.time) line(points, color, { lineWidth: 2 });
      }
    }
    // La fecha a la que se pidió ir lleva su propia marca, junto a las de tus datos.
    const target = focus && candles.length ? barOn(candles, focus.day) : null;
    const markers = [...(annotations?.markers ?? []), ...patternLabels];
    if (target != null) markers.push({ time: candles[target].time, position: "aboveBar", shape: "arrowDown", color: p.b, text: "Aquí" });
    // Texto libre: va en el punto exacto (fecha y precio) que se eligió, no sobre la vela.
    const textTime = snapper(candles); // un fin de semana cae en la siguiente sesión, como las notas
    for (const drawing of drawings) {
      const time = drawing.kind === "text" ? textTime(drawing.points[0].time) : null;
      if (!time) continue;
      const text = drawing.text.length > 40 ? `${drawing.text.slice(0, 39)}…` : drawing.text;
      markers.push({ time, position: "atPriceMiddle", price: Number(drawing.points[0].price), shape: "circle", size: 0.5, color: drawing.id === selectedDrawing ? p.up : p.text, text });
    }
    markers.sort((a, b) => (a.time < b.time ? -1 : a.time > b.time ? 1 : 0));
    if (priceSeries && markers.length) createSeriesMarkers(priceSeries, markers);
    if (priceSeries && annotations) {
      for (const priceLine of annotations.priceLines) priceSeries.createPriceLine({ axisLabelVisible: true, ...priceLine });
    }
    if (priceSeries) chart.subscribeClick((event) => {
      const handler = onPointRef.current;
      if (!handler || !event.point || !event.time || (event.paneIndex != null && event.paneIndex !== 0)) return;
      const price = priceSeries.coordinateToPrice(event.point.y);
      if (price != null && price > 0 && typeof event.time === "string") handler({ time: event.time, price: Number(price).toFixed(4) });
    });
    const byTime = new Map(candles.map((c) => [c.time, c]));
    chart.subscribeCrosshairMove((param) => setHover({ candles, bar: param.time != null ? byTime.get(param.time) ?? null : null }));
    let pane = 1;
    if (panes.volume && candles.some((c) => c.volume != null)) {
      chart.addSeries(HistogramSeries, { color: p.c, priceLineVisible: false, lastValueVisible: false, priceFormat: volumeFormat }, pane)
        .setData(candles.filter((c) => c.volume != null).map((c) => ({ time: c.time, value: c.volume, color: `${c.close >= c.open ? p.up : p.down}73` })));
      pane += 1;
    }
    if (panes.rsi && data.series?.rsi?.length) {
      line(data.series.rsi, p.a, { lineWidth: 2 }, pane);
      [30, 70].forEach((v) => line(data.series.rsi.map((x) => ({ time: x.time, value: v })), p.grid, { lineStyle: 2 }, pane));
      pane += 1;
    }
    if (panes.macd && data.series?.macd?.length) {
      chart.addSeries(HistogramSeries, { color: p.c, priceLineVisible: false, lastValueVisible: false }, pane)
        .setData(data.series.macd_histogram.map((x) => ({ time: x.time, value: x.value, color: x.value >= 0 ? p.up : p.down })));
      line(data.series.macd, p.a, {}, pane);
      line(data.series.macd_signal, p.b, {}, pane);
      pane += 1;
    }
    if (panes.stoch && data.series?.stoch_k?.length) {
      line(data.series.stoch_k, p.a, { lineWidth: 2 }, pane);
      line(data.series.stoch_d, p.b, {}, pane);
      [20, 80].forEach((v) => line(data.series.stoch_k.map((x) => ({ time: x.time, value: v })), p.grid, { lineStyle: 2 }, pane));
      pane += 1;
    }
    if (panes.adx && data.series?.adx?.length) {
      line(data.series.adx, p.a, { lineWidth: 2 }, pane);
      line(data.series.plus_di, p.up, {}, pane);
      line(data.series.minus_di, p.down, {}, pane);
      pane += 1;
    }
    if (panes.obv && data.series?.obv?.length) line(data.series.obv, p.c, { lineWidth: 2 }, pane);
    // Mismas velas y mismo rango: se respeta lo que el usuario acercó o desplazó.
    const scale = chart.timeScale();
    const saved = view.current;
    if (target != null && (saved.focus !== focus || saved.candles !== candles)) {
      const half = Math.round((range || 60) / 2);
      scale.setVisibleLogicalRange({ from: target - half, to: target + half });
    } else if (saved.candles === candles && saved.range === range && saved.logical) {
      // Una proyección recién añadida se muestra entera; lo demás conserva la vista.
      const to = ahead > saved.ahead ? Math.max(saved.logical.to, candles.length - 1 + ahead) : saved.logical.to;
      scale.setVisibleLogicalRange({ from: saved.logical.from, to });
    }
    else if (range && candles.length) scale.setVisibleLogicalRange({ from: Math.max(0, candles.length - range), to: candles.length - 1 + ahead });
    else scale.fitContent();
    view.current = { candles, range, focus, ahead, logical: scale.getVisibleLogicalRange() };
    scale.subscribeVisibleLogicalRangeChange((logical) => { if (logical) view.current.logical = logical; });
    const observer = new ResizeObserver(() => chart.applyOptions({ width: box.clientWidth }));
    observer.observe(box);
    drawn.current = { chart, priceSeries, last: candles[candles.length - 1]?.time, color: p.b };
    return () => { drawn.current = null; observer.disconnect(); chart.remove(); };
  }, [data, overlays, panes, height, drawings, selectedDrawing, range, annotations, type, focus, theme]);

  // Pincel: mientras está activo, arrastrar dibuja en vez de desplazar el gráfico.
  useEffect(() => {
    const box = ref.current;
    const current = drawn.current;
    if (!brushing || !box || !current?.priceSeries) return undefined;
    const { chart, priceSeries, last, color } = current;
    chart.applyOptions({ handleScroll: false, handleScale: false });
    let stroke = null;
    let previous = null;
    const locate = (event) => {
      const area = chart.chartElement().getBoundingClientRect();
      const [x, y] = [event.clientX - area.left, event.clientY - area.top];
      if (y < 0 || y > chart.panes()[0].getHeight()) return null;
      const time = chart.timeScale().coordinateToTime(x);
      const price = priceSeries.coordinateToPrice(y);
      return typeof time === "string" && time <= last && price > 0 ? { x, y, point: { time, price: Number(price).toFixed(4) } } : null;
    };
    const move = (event) => {
      const at = stroke && locate(event);
      if (!at || (previous && Math.hypot(at.x - previous.x, at.y - previous.y) < 3)) return;
      previous = at;
      stroke.add(at.point);
    };
    const down = (event) => {
      if (event.button !== 0 || !locate(event)) return;
      box.setPointerCapture(event.pointerId);
      stroke = new BrushStroke([], color);
      previous = null;
      priceSeries.attachPrimitive(stroke);
      move(event);
    };
    const up = () => {
      if (!stroke) return;
      const { points } = stroke;
      priceSeries.detachPrimitive(stroke);
      stroke = null;
      onStrokeRef.current?.(thinStroke(points));
    };
    box.addEventListener("pointerdown", down);
    box.addEventListener("pointermove", move);
    box.addEventListener("pointerup", up);
    box.addEventListener("pointercancel", up);
    return () => {
      box.removeEventListener("pointerdown", down);
      box.removeEventListener("pointermove", move);
      box.removeEventListener("pointerup", up);
      box.removeEventListener("pointercancel", up);
      if (drawn.current?.chart === chart) chart.applyOptions({ handleScroll: true, handleScale: true });
    };
  }, [brushing, data, overlays, panes, height, drawings, selectedDrawing, range, annotations, type, focus, theme]);
  const candles = data?.candles ?? [];
  const bar = (hover?.candles === candles && hover.bar) || candles[focus ? barOn(candles, focus.day) : candles.length - 1];
  return (
    <div className="chart-frame">
      <ChartLegend bar={bar} events={bar ? annotations?.byTime.get(bar.time) : null} picking={!!onPoint} />
      <div ref={ref} className={`chartbox${onPoint || brushing ? " picking" : ""}`} style={brushing ? { touchAction: "none" } : undefined} role="img" aria-label="Gráfica de precios con indicadores y tus anotaciones" />
    </div>
  );
}

function Notes({ items }) {
  const list = (items ?? []).filter(Boolean);
  return list.length ? <div className="card"><h2>Avisos</h2><ul className="pending-list">{list.map((w) => (<li key={w}>{w}</li>))}</ul></div> : null;
}

/* --------------------------------- Diario --------------------------------- */
function Daily({ ticker, instrumentId, currency, symbols, refreshVersion }) {
  const theme = useResolvedTheme(); // niveles y marcas toman su color de la paleta vigente
  const guard = useGuard();
  const [state, setState] = useState({ status: "loading" });
  const [overlays, setOverlays] = useState({ sma: false, ema: true, bollinger: false, donchian: false });
  const [panes, setPanes] = useState({ rsi: true, macd: false, volume: true, stoch: false, adx: false, obv: false });
  const [range, setRange] = useState(252);
  const [interval, setBarInterval] = useState("d");
  const [chartType, setChartType] = useState("candles");
  const [focus, setFocus] = useState(null);
  const [drawings, setDrawings] = useState([]);
  const [drawingMode, setDrawingMode] = useState("");
  const [firstPoint, setFirstPoint] = useState(null);
  const [basePoints, setBasePoints] = useState(null); // los dos puntos de la línea base de un canal
  const [selectedDrawing, setSelectedDrawing] = useState(null);
  const [drawingMessage, setDrawingMessage] = useState("");
  const [pattern, setPattern] = useState("head_shoulders");
  const [patternPoints, setPatternPoints] = useState([]); // clics del patrón que se está trazando
  const [manualKind, setManualKind] = useState("horizontal");
  const [measure, setMeasure] = useState(null); // no se guarda: dos puntos para leer el cambio entre ellos
  const [noteDraft, setNoteDraft] = useState(null);
  const [events, setEvents] = useState(null);
  const [eventsError, setEventsError] = useState("");
  const [layers, setLayers] = useState(DEFAULT_LAYERS);

  useEffect(() => {
    if (!ticker) return undefined;
    let alive = true;
    api(`/api/v1/technical/analyze?ticker=${encodeURIComponent(ticker)}&instrument_id=${instrumentId}&days=5000&interval=${interval}`)
      .then((d) => { if (alive) setState({ status: "ready", data: d }); })
      .catch((err) => { if (alive && !guard(err)) setState({ status: "error", message: err.message }); });
    return () => { alive = false; };
  }, [ticker, instrumentId, interval, guard, refreshVersion]);

  useEffect(() => {
    if (!instrumentId) return undefined;
    let alive = true;
    api(`/api/v1/technical/drawings?instrument_id=${instrumentId}`)
      .then((data) => { if (alive) setDrawings(data); })
      .catch((error) => { if (alive && !guard(error)) setDrawingMessage(error.message); });
    return () => { alive = false; };
  }, [instrumentId, guard]);

  useEffect(() => {
    if (!instrumentId) return undefined;
    let alive = true;
    api(`/api/v1/technical/chart-events?instrument_id=${instrumentId}`)
      .then((data) => { if (alive) { setEvents(data); setEventsError(""); } })
      .catch((error) => { if (alive && !guard(error)) setEventsError(`No se pudieron cargar tus operaciones: ${error.message}`); });
    return () => { alive = false; };
  }, [instrumentId, guard, refreshVersion]);

  const data = state.status === "ready" && state.data.evaluable ? state.data : null;
  // Memorizados: si cambian en cada render, el gráfico se redibuja y pierde el acercamiento.
  const chartData = useMemo(() => {
    if (!data) return null;
    const p = palette();
    return { ...data, levelLines: (data.context.levels ?? []).slice(0, 4).map((lv) => ({ price: lv.price, color: lv.kind === "support" ? p.up : p.down })) };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- el tema cambia la paleta
  }, [data, theme]);
  // Al cambiar de emisora, lo de la anterior no se dibuja mientras llega lo nuevo.
  const sameInstrument = (id) => String(id) === String(instrumentId);
  const ownEvents = events && sameInstrument(events.instrument_id) ? events : null;
  const ownDrawings = useMemo(() => drawings.filter((item) => String(item.instrument_id) === String(instrumentId)), [drawings, instrumentId]);
  const chartCurrency = ownEvents?.currency ?? currency;
  const annotations = useMemo(
    () => (data ? buildLayers({ events: ownEvents, drawings: ownDrawings, candles: data.candles, currency: chartCurrency, layers, palette: palette() }) : null),
    // eslint-disable-next-line react-hooks/exhaustive-deps -- el tema cambia la paleta
    [data, ownEvents, ownDrawings, chartCurrency, layers, theme],
  );
  const closeOn = useCallback((day) => {
    const candles = data?.candles ?? [];
    const found = data?.interval && data.interval !== "d"
      ? candles.find((c) => c.time >= day) ?? candles[candles.length - 1]
      : [...candles].reverse().find((c) => c.time <= day) ?? candles[0];
    return found ? String(found.close) : "1";
  }, [data]);

  const saveDrawing = useCallback(async (kind, points, text = "") => {
    try {
      const item = await api("/api/v1/technical/drawings", { method: "POST", body: { instrument_id: instrumentId, kind, points, text } });
      setDrawings((current) => [...current, item]);
      setSelectedDrawing(item.id); setDrawingMode(""); setFirstPoint(null); setBasePoints(null); setPatternPoints([]); setNoteDraft(null);
      setDrawingMessage(kind === "note" ? "Nota guardada." : kind === "text" ? "Texto guardado." : "Dibujo guardado.");
    } catch (error) { if (!guard(error)) setDrawingMessage(error.message); }
  }, [instrumentId, guard]);
  const showMeasure = useCallback((points) => {
    setMeasure({ points, instrumentId });
    setDrawingMessage("Medición lista: el resultado está bajo el gráfico.");
  }, [instrumentId]);
  const saveStroke = useCallback((points) => {
    if (points.length < 2) setDrawingMessage("El trazo es muy corto: mantén pulsado y arrastra sobre las velas.");
    else saveDrawing("brush", points);
  }, [saveDrawing]);
  const chartPoint = useCallback((point) => {
    const last = data?.candles[data.candles.length - 1]?.time;
    if (last && point.time > last) { setDrawingMessage("Elige una vela con datos: a la derecha solo hay fechas futuras."); return; }
    if (drawingMode === "note") { setNoteDraft({ ...point, instrumentId }); setDrawingMessage(`Escribe qué pasó el ${fmtDay(point.time)}.`); }
    if (drawingMode === "text") { setNoteDraft({ ...point, instrumentId, kind: "text" }); setDrawingMessage("Escribe el texto de ese punto."); }
    if (drawingMode === "horizontal") saveDrawing("horizontal", [point]);
    if (drawingMode === "measure") {
      if (!firstPoint) { setFirstPoint(point); setMeasure(null); setDrawingMessage("Selecciona el punto final."); }
      else { showMeasure([firstPoint, point]); setDrawingMode(""); setFirstPoint(null); }
    }
    if (drawingMode === "pattern") {
      const next = [...patternPoints, point];
      const steps = PATTERNS[pattern].points;
      if (patternPoints.length && point.time <= patternPoints[patternPoints.length - 1].time) setDrawingMessage(`Elige una fecha posterior a la del punto anterior: falta ${steps[patternPoints.length][0]}.`);
      else {
        setPatternPoints(next);
        if (next.length === steps.length) saveDrawing("pattern", next, pattern);
        else setDrawingMessage(`Punto ${next.length + 1} de ${steps.length}: ${steps[next.length][0]}.`);
      }
    }
    if (["trend", "fib", "ray", "channel", "projection"].includes(drawingMode)) {
      if (basePoints) saveDrawing(drawingMode, [...basePoints, point]);
      else if (!firstPoint) { setFirstPoint(point); setDrawingMessage("Selecciona el segundo punto en otra fecha."); }
      else if (firstPoint.time === point.time) setDrawingMessage("Elige una fecha distinta para el segundo punto.");
      else if (drawingMode === "channel") { setBasePoints([firstPoint, point]); setDrawingMessage("Selecciona un punto por donde pase la paralela."); }
      else if (drawingMode === "projection") { setBasePoints([firstPoint, point]); setDrawingMessage("Selecciona desde dónde se repetiría el movimiento."); }
      else saveDrawing(drawingMode, [firstPoint, point]);
    }
  }, [data, drawingMode, firstPoint, basePoints, pattern, patternPoints, saveDrawing, showMeasure, instrumentId]);
  async function removeDrawing(id) {
    try { await api(`/api/v1/technical/drawings/${id}`, { method: "DELETE" }); setDrawings((current) => current.filter((d) => d.id !== id)); setSelectedDrawing(null); setDrawingMessage("Dibujo eliminado."); }
    catch (error) { if (!guard(error)) setDrawingMessage(error.message); }
  }
  function submitDrawing(event) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const kind = form.get("kind");
    if (kind === "note") { saveDrawing("note", [{ time: form.get("date1"), price: closeOn(form.get("date1")) }], form.get("text")); return; }
    if (kind === "pattern") {
      saveDrawing("pattern", PATTERNS[pattern].points.map((_, i) => ({ time: form.get(`date${i + 1}`), price: form.get(`price${i + 1}`) })), pattern);
      return;
    }
    const points = [{ time: form.get("date1"), price: form.get("price1") }];
    if (kind === "text") { saveDrawing("text", points, form.get("text")); return; }
    for (let n = 2; n <= pointsFor(kind); n += 1) points.push({ time: form.get(`date${n}`), price: form.get(`price${n}`) });
    if (kind === "measure") showMeasure(points);
    else saveDrawing(kind, points);
  }
  function submitNote(event) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const day = form.get("date");
    if (noteDraft.kind === "text") saveDrawing("text", [{ time: day, price: form.get("price") }], form.get("text"));
    else saveDrawing("note", [{ time: day, price: closeOn(day) }], form.get("text"));
  }
  function goToDate(event) {
    event.preventDefault();
    setFocus({ day: new FormData(event.currentTarget).get("day"), instrumentId });
  }
  function startMode(mode, message) { setMeasure(null); setDrawingMode(mode); setFirstPoint(null); setBasePoints(null); setPatternPoints([]); setNoteDraft(null); setDrawingMessage(message); }
  function choosePattern(event) {
    setPattern(event.target.value);
    if (drawingMode === "pattern") startMode("", "");
  }

  // La medición y el patrón a medio trazar se dibujan como uno más mientras están a la vista.
  const chartDrawings = useMemo(() => {
    const extra = [];
    if (measure && String(measure.instrumentId) === String(instrumentId)) extra.push({ id: "medicion", kind: "trend", points: measure.points });
    if (patternPoints.length) extra.push({ id: "borrador", kind: "pattern", text: pattern, points: patternPoints });
    return extra.length ? [...ownDrawings, ...extra] : ownDrawings;
  }, [ownDrawings, measure, instrumentId, pattern, patternPoints]);

  if (!ticker) return <div className="technical-chart-area card empty"><h2>Sin emisoras</h2><p>{symbols === null ? "Cargando…" : "Carga tu reporte en Portafolio o busca una emisora en el mercado."}</p></div>;
  if (state.status === "loading") return <Loading className="technical-chart-area" rows={[72, 88, 560]} />;
  if (state.status === "error") return <p className="technical-chart-area error" role="alert">{state.message}</p>;
  const d = state.data;
  if (!d.evaluable) return <div className="technical-chart-area card empty"><h2>Sin historial de {ticker}</h2><p>{d.note}</p></div>;
  const f = d.freshness;
  const paneCount = Object.values(panes).filter(Boolean).length;
  const projections = ownDrawings.filter((item) => item.kind === "projection").map((item) => describeProjection(item, d.candles, d.interval)).filter(Boolean);
  const summary = [...new Set([...describeEvents(ownEvents), ...(annotations?.notes ?? []), ...projections])];
  return (
    <div className="technical-chart-area stack">
      {(f.stale || !d.has_ohlc) && <p className="notice warn" role="status">
        {f.stale && "El historial está desactualizado: actualízalo antes de usar estas cifras. "}
        {!d.has_ohlc && "Faltan máximos, mínimos o volumen: se dibuja una línea y no hay ATR ni volumen relativo. Actualiza el historial para completarlos."}
      </p>}
      {f.split_adjusted_until && <p className="notice" role="note">Hubo un split: los precios hasta el {fmtDay(f.split_adjusted_until)} se muestran en la base actual. El cierre guardado no cambia.</p>}
      <ChartHead ticker={ticker} currency={currency} data={d} />
      <div className="chart-controls">
        <div className="segmented" role="group" aria-label="Periodo de cada vela">
          {INTERVALS.map(([value, label]) => <button key={value} type="button" aria-pressed={interval === value} onClick={() => setBarInterval(value)}>{label}</button>)}
        </div>
        <div className="segmented" role="group" aria-label="Rango visible">
          {RANGES.map(([value, label]) => <button key={label} type="button" aria-pressed={range === value} onClick={() => { setRange(value); setFocus(null); }}>{label}</button>)}
        </div>
        {d.has_ohlc && <label className="chart-type">Estilo
          <select value={chartType} onChange={(e) => setChartType(e.target.value)}>{CHART_TYPES.map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select>
        </label>}
        <form className="chart-goto" onSubmit={goToDate}>
          <label>Ir a<input key={instrumentId} name="day" type="date" required min={d.candles[0]?.start ?? d.candles[0]?.time} max={d.candles[d.candles.length - 1]?.time} /></label>
          <button type="submit" className="ghost">Ir</button>
        </form>
        <div className="chart-toggles" role="group" aria-label="Indicadores">
          {OVERLAYS.map(([k, l, colors]) => (
            <label key={k} className="check"><input type="checkbox" checked={overlays[k]} onChange={(e) => setOverlays({ ...overlays, [k]: e.target.checked })} /> {l}{colors.map((c) => <i key={c} style={{ background: palette()[c] }} aria-hidden="true" />)}</label>
          ))}
          {PANES.map(([k, l]) => (
            <label key={k} className="check"><input type="checkbox" checked={panes[k]} onChange={(e) => setPanes({ ...panes, [k]: e.target.checked })} /> {l}</label>
          ))}
        </div>
        <div className="chart-toggles" role="group" aria-label="Tus datos en el gráfico">
          {LAYERS.map(([k, l]) => (
            <label key={k} className="check"><input type="checkbox" checked={layers[k]} onChange={(e) => setLayers({ ...layers, [k]: e.target.checked })} /> {l}</label>
          ))}
        </div>
      </div>
      <PriceChart data={chartData} overlays={overlays} panes={panes} height={paneCount ? 560 + Math.max(0, paneCount - 3) * 90 : 420} drawings={chartDrawings} selectedDrawing={selectedDrawing} range={range && Math.max(2, Math.round(range / sessionsPerBar(d.interval)))} onPoint={drawingMode && drawingMode !== "brush" ? chartPoint : undefined} onStroke={drawingMode === "brush" ? saveStroke : undefined} type={chartType} focus={focus && sameInstrument(focus.instrumentId) ? focus : null} annotations={annotations} />
      {measure && sameInstrument(measure.instrumentId) && (
        <p className="notice" role="status">{describeMeasure(measure.points, d.candles)} <button type="button" className="ghost" onClick={() => { setMeasure(null); setDrawingMessage(""); }}>Quitar medición</button></p>
      )}
      {noteDraft && sameInstrument(noteDraft.instrumentId) && (
        <form className="technical-drawing-form chart-note-form" onSubmit={submitNote}>
          <label>Fecha<input key={noteDraft.time} name="date" type="date" required defaultValue={noteDraft.time} /></label>
          {noteDraft.kind === "text" && <label>Precio<input key={noteDraft.price} name="price" type="number" min="0.00000001" step="any" required defaultValue={noteDraft.price} /></label>}
          <label className="wide">{noteDraft.kind === "text" ? "Texto" : "Qué pasó"}<input key={noteDraft.kind ?? "note"} name="text" required maxLength={280} autoFocus placeholder={noteDraft.kind === "text" ? "Ej.: zona donde compraría" : "Ej.: reporte trimestral, compré por la tesis…"} /></label>
          <button type="submit">{noteDraft.kind === "text" ? "Guardar texto" : "Guardar nota"}</button>
          <button type="button" className="ghost" onClick={() => startMode("", "")}>Cancelar</button>
        </form>
      )}
      {d.interval !== "d" && <p className="muted small">Los indicadores del gráfico usan velas {d.interval === "w" ? "semanales" : "mensuales"}. La variación, RSI, ATR, señales y soportes siguen siendo diarios.</p>}
      <section className="chart-events" aria-label="Tus datos sobre el gráfico">
        {eventsError && <p className="error small" role="alert">{eventsError}</p>}
        {summary.length > 0 && <ul className="muted small">{summary.map((line) => <li key={line}>{line}</li>)}</ul>}
        <p className="muted small">
          Marcas: <b>C</b> compra · <b>V</b> venta · <b>D</b> dividendo · <b>S</b> split · <b>T</b> tesis · <b>N</b> nota. Pasa el cursor por una vela para ver el detalle.
          {chartData.levelLines.length > 0 && " Líneas punteadas: soportes (verde) y resistencias (rojo) calculados con el historial."}
        </p>
        {annotations?.listed.length > 0 && (
          <details>
            <summary>Eventos en el gráfico ({annotations.listed.length} {INTERVALS.find(([key]) => key === d.interval)?.[3] ?? "días"})</summary>
            <ul className="chart-event-list">
              {annotations.listed.map(([time, texts]) => <li key={time}><time dateTime={time}>{fmtDay(time)}</time><span>{texts.join(" · ")}</span></li>)}
            </ul>
          </details>
        )}
      </section>
      <details className="technical-drawings">
        <summary>Notas y dibujos personales ({ownDrawings.length})</summary>
        <p className="muted small">Se guardan en tu cuenta para esta emisora; son independientes de los niveles calculados.</p>
        <div className="actions">
          <button type="button" className={drawingMode === "note" ? "" : "ghost"} onClick={() => startMode("note", "Haz clic en la vela del día que quieres anotar.")}>Nota en una fecha</button>
          <button type="button" className={drawingMode === "text" ? "" : "ghost"} onClick={() => startMode("text", "Haz clic donde quieres el texto.")}>Texto en un punto</button>
          <button type="button" className={drawingMode === "horizontal" ? "" : "ghost"} onClick={() => startMode("horizontal", "Haz clic sobre el gráfico para colocar el nivel.")}>Nivel horizontal</button>
          <button type="button" className={drawingMode === "trend" ? "" : "ghost"} onClick={() => startMode("trend", "Selecciona dos puntos en el gráfico.")}>Línea de tendencia</button>
          <button type="button" className={drawingMode === "ray" ? "" : "ghost"} onClick={() => startMode("ray", "Selecciona dos puntos: la línea seguirá hasta la última vela.")}>Rayo</button>
          <button type="button" className={drawingMode === "channel" ? "" : "ghost"} onClick={() => startMode("channel", "Selecciona dos puntos para la línea base.")}>Canal paralelo</button>
          <button type="button" className={drawingMode === "fib" ? "" : "ghost"} onClick={() => startMode("fib", "Selecciona el inicio y el fin del movimiento.")}>Fibonacci</button>
          <button type="button" className={drawingMode === "projection" ? "" : "ghost"} onClick={() => startMode("projection", "Selecciona el inicio y el fin del movimiento que quieres repetir.")}>Proyección</button>
          <button type="button" className={drawingMode === "brush" ? "" : "ghost"} onClick={() => startMode("brush", "Mantén pulsado y arrastra sobre las velas para dibujar.")}>Pincel</button>
          <button type="button" className={drawingMode === "measure" ? "" : "ghost"} onClick={() => startMode("measure", "Selecciona el punto inicial.")}>Medir</button>
          {drawingMode && <button type="button" className="ghost" onClick={() => startMode("", "")}>Cancelar</button>}
        </div>
        <div className="actions">
          <label>Patrón <select value={pattern} onChange={choosePattern}>{Object.entries(PATTERNS).map(([key, item]) => <option key={key} value={key}>{item.name}</option>)}</select></label>
          <button type="button" className={drawingMode === "pattern" ? "" : "ghost"} onClick={() => startMode("pattern", `Punto 1 de ${PATTERNS[pattern].points.length}: ${PATTERNS[pattern].points[0][0]}.`)}>Trazar patrón</button>
        </div>
        <p className="muted small">Los patrones los marcas tú: la app no los reconoce ni predice lo que sigue.</p>
        <p role="status" className="muted small">{drawingMessage}</p>
        <details><summary>Introducir puntos con teclado</summary>
          <form className="technical-drawing-form" onSubmit={submitDrawing}>
            <label>Tipo<select name="kind" value={manualKind} onChange={(e) => setManualKind(e.target.value)}><option value="note">Nota</option><option value="text">Texto en un punto</option><option value="horizontal">Nivel horizontal</option><option value="trend">Línea de tendencia</option><option value="ray">Rayo</option><option value="channel">Canal paralelo</option><option value="fib">Fibonacci</option><option value="projection">Proyección</option><option value="pattern">Patrón: {PATTERNS[pattern].name}</option><option value="measure">Medición (no se guarda)</option></select></label>
            {manualKind === "pattern" && PATTERNS[pattern].points.map(([name], i) => <fieldset key={`${pattern}-${name}`} className="wide" style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8, minWidth: 0, margin: 0, border: "1px solid var(--line)", borderRadius: "var(--radius)" }}><legend>{i + 1}. {name}</legend>
              <label>Fecha<input name={`date${i + 1}`} type="date" required /></label><label>Precio<input name={`price${i + 1}`} type="number" min="0.00000001" step="any" required /></label></fieldset>)}
            {manualKind !== "pattern" && <label>{["note", "text"].includes(manualKind) ? "Fecha" : "Fecha inicial"}<input name="date1" type="date" required defaultValue={String(d.as_of)} /></label>}
            {manualKind === "pattern" ? null : manualKind === "note"
              ? <label className="wide">Qué pasó<input name="text" required maxLength={280} /></label>
              : <label>{manualKind === "text" ? "Precio" : "Precio inicial"}<input name="price1" type="number" min="0.00000001" step="any" required /></label>}
            {manualKind === "text" && <label className="wide">Texto<input name="text" required maxLength={280} /></label>}
            {!["note", "horizontal", "text", "pattern"].includes(manualKind) && <><label>Fecha final<input name="date2" type="date" required /></label><label>Precio final<input name="price2" type="number" min="0.00000001" step="any" required /></label></>}
            {manualKind === "channel" && <><label>Fecha de la paralela<input name="date3" type="date" required /></label><label>Precio de la paralela<input name="price3" type="number" min="0.00000001" step="any" required /></label></>}
            {manualKind === "projection" && <><label>Fecha de arranque<input name="date3" type="date" required /></label><label>Precio de arranque<input name="price3" type="number" min="0.00000001" step="any" required /></label></>}
            <button type="submit">{manualKind === "note" ? "Guardar nota" : manualKind === "measure" ? "Medir" : manualKind === "text" ? "Guardar texto" : "Guardar dibujo"}</button>
          </form>
        </details>
        {ownDrawings.length > 0 && <ul className="technical-drawing-list">{ownDrawings.map((drawing) => <li key={drawing.id}>
          <button type="button" className="ghost" aria-pressed={selectedDrawing === drawing.id} onClick={() => setSelectedDrawing(drawing.id)}>{drawing.kind === "note" ? `Nota del ${fmtDay(drawing.points[0].time)}: ${drawing.text}` : drawing.kind === "text" ? `Texto del ${fmtDay(drawing.points[0].time)} en ${fmtQuote(drawing.points[0].price, currency)}: ${drawing.text}` : drawing.kind === "pattern" ? `Patrón ${PATTERNS[drawing.text]?.name ?? drawing.text}: del ${fmtDay(drawing.points[0].time)} al ${fmtDay(drawing.points[drawing.points.length - 1].time)}` : drawing.kind === "brush" ? `Pincel: trazo del ${fmtDay(drawing.points[0].time)} al ${fmtDay(drawing.points[drawing.points.length - 1].time)}` : `${DRAWING_NAMES[drawing.kind]}: ${drawing.points.map((p) => `${p.time} · ${fmtQuote(p.price, currency)}`).join(" → ")}`}</button>
          {drawing.split_ratio && <small className="src">Precios ajustados por un split posterior</small>}
          <button type="button" className="ghost" aria-label={`Eliminar dibujo ${drawing.id}`} onClick={() => removeDrawing(drawing.id)}>Eliminar</button>
        </li>)}</ul>}
      </details>
      <Signals signals={d.signals} />
      {d.plan_suggestion && (
        <section className="card example-plan"><h2>Aritmética de ejemplo</h2>
          <dl>
            <div><dt>Entrada</dt><dd>{fmtQuote(d.plan_suggestion.entry, currency)}</dd></div>
            <div><dt>Stop</dt><dd>{fmtQuote(d.plan_suggestion.stop, currency)}</dd></div>
            <div><dt>Objetivo</dt><dd>{fmtQuote(d.plan_suggestion.target, currency)}</dd></div>
          </dl>
          <p className="muted small">{d.plan_suggestion.basis}</p></section>
      )}
      <div className="footnotes">
        <p>{f.note} Los indicadores usan el historial previo disponible, hasta 5,000 sesiones.</p>
        <p>{d.note}</p>
        <p>Gráficas: <a href="https://www.tradingview.com/" target="_blank" rel="noreferrer">TradingView Lightweight Charts™</a> (Apache-2.0).</p>
      </div>
    </div>
  );
}

/* --------------------------------- Intradía -------------------------------- */
/**
 * Hora de la bolsa como si fuera UTC. El gráfico solo dibuja en UTC; así el eje, la leyenda y las rupturas
 * (que el servidor da en hora de la bolsa) usan el mismo reloj. "2026-12-18T09:30:00-05:00" -> 09:30.
 */
const exchangeTime = (iso) => Date.parse(`${iso.slice(0, 19)}Z`) / 1000;
const zoneLabel = (tz) => (tz === "America/New_York" ? "hora de Nueva York" : `hora de ${tz}`);
const HYGIENE = {
  dropped_null: "velas sin precio", dropped_off_grid: "cotizaciones fuera de la cuadrícula de 5 min", dropped_extended_hours: "velas fuera de horario",
  dropped_incomplete: "velas sin terminar", volume_missing: "velas sin volumen", volume_cumulative: "velas con el volumen de todo el día, que no cuentan en el VWAP",
};
const minutesAgo = (min) => (min == null ? "—" : min < 60 ? `${Math.round(min)} min` : fmtAge(min / 60));

function Intraday({ ticker, instrumentId }) {
  useResolvedTheme(); // los niveles toman su color de la paleta vigente
  const guard = useGuard();
  const [state, setState] = useState({ status: "idle" });

  async function load() {
    setState({ status: "loading" });
    try {
      setState({ status: "ready", data: await api(`/api/v1/technical/intraday?ticker=${encodeURIComponent(ticker)}&instrument_id=${encodeURIComponent(instrumentId)}`) });
    } catch (err) {
      if (!guard(err)) setState({ status: "error", message: err.message });
    }
  }
  const d = state.status === "ready" ? state.data : null;
  const chartData = d?.evaluable
    ? {
        candles: d.bars.map((b) => ({ time: exchangeTime(b.time), open: b.open, high: b.high, low: b.low, close: b.close })),
        vwap: d.vwap.map((p) => ({ time: exchangeTime(p.time), value: Number(p.value) })),
        intraday: true,
        levelLines: d.orb?.range_high ? [{ price: d.orb.range_high, color: palette().up }, { price: d.orb.range_low, color: palette().down }] : [],
      }
    : null;
  return (
    <div className="stack">
      <div className="row-actions">
        <button type="button" onClick={load} disabled={!ticker || state.status === "loading"}>{state.status === "loading" ? "Consultando…" : `Cargar sesión de ${ticker ?? "…"}`}</button>
        <span className="muted small">Consulta a Yahoo Finance (no oficial) solo el símbolo; máx. 6 por minuto.</span>
      </div>
      {state.status === "error" && <p role="alert" className="error">{state.message}</p>}
      {d && !d.evaluable && <div className="card empty"><h2>Sin velas útiles</h2><p>{d.note}</p></div>}
      {d?.evaluable && (
        <>
          <p className={`notice ${d.freshness.state === "retrasado" || !d.usable ? "warn" : ""}`} role="status">
            Sesión del {fmtDay(d.session)} · {d.freshness.state.replace("_", " ")} (última vela hace {minutesAgo(d.freshness.age_minutes)}). El gráfico usa la {zoneLabel(d.timezone)}. {d.freshness.note}
            {!d.usable && ` Faltan franjas: ${d.missing_slots.join(", ")} — sesión NO usable.`}
          </p>
          <PriceChart data={chartData} overlays={NO_LAYERS} panes={NO_LAYERS} height={420} />
          <ul className="intraday-key"><li><i className="key-vwap" />VWAP</li><li><i className="key-high" />Máximo de apertura</li><li><i className="key-low" />Mínimo de apertura</li></ul>
          <div className="stats">
            <div className="card stat"><span className="label">Rango de apertura ({d.orb.or_minutes ?? 15} min)</span><strong>{fmtQuote(d.orb.range_low, d.currency)} – {fmtQuote(d.orb.range_high, d.currency)}</strong></div>
            <div className="card stat"><span className="label">Ruptura alcista</span><strong>{d.orb.hit ? `${d.orb.hit.time} a ${fmtQuote(d.orb.hit.close, d.currency)}` : "No"}</strong></div>
            <div className="card stat"><span className="label">Ruptura bajista</span><strong>{d.orb.breakdown ? `${d.orb.breakdown.time} a ${fmtQuote(d.orb.breakdown.close, d.currency)}` : "No"}</strong></div>
            <div className="card stat"><span className="label">VWAP final</span><strong>{d.vwap.length ? fmtQuote(d.vwap[d.vwap.length - 1].value, d.currency) : "—"}</strong></div>
          </div>
          <p className="muted small">{d.orb.rule}</p>
          <Notes items={[d.note, `Limpieza de datos: ${Object.entries(d.hygiene).filter(([, v]) => v).map(([k, v]) => `${HYGIENE[k] ?? k} (${v})`).join(", ") || "nada que descartar"}.`]} />
        </>
      )}
    </div>
  );
}

/* ---------------------------------- Plan ---------------------------------- */
function Plan() {
  const guard = useGuard();
  const [state, setState] = useState({ status: "idle" });
  async function run(e) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    const body = { entry: num(f.get("entry")), stop: num(f.get("stop")), target: num(f.get("target")), capital: num(f.get("capital")) };
    ["risk_budget", "slippage_pct", "commission_per_trade", "daily_loss_so_far"].forEach((k) => { if (num(f.get(k))) body[k] = num(f.get(k)); });
    if (num(f.get("shares_scale"))) body.shares_scale = num(f.get("shares_scale"));
    const limits = {};
    ["max_risk_per_trade_pct", "max_position_pct", "min_reward_risk", "max_daily_loss_pct"].forEach((k) => { if (num(f.get(k))) limits[k] = num(f.get(k)); });
    if (Object.keys(limits).length) body.limits = limits;
    setState({ status: "loading" });
    try {
      setState({ status: "ready", data: await api("/api/v1/technical/trade-plan", { method: "POST", body }) });
    } catch (err) {
      if (!guard(err)) setState({ status: "error", message: err.message });
    }
  }
  const d = state.status === "ready" ? state.data : null;
  return (
    <div className="stack">
      <form className="card form" onSubmit={run}>
        <fieldset>
          <legend>Operación (solo compras)</legend>
          {[["entry", "Entrada", "100"], ["stop", "Stop", "98"], ["target", "Objetivo", "104"], ["capital", "Capital", "10000"]].map(([n, l, ph]) => (
            <label className="field" key={n}><span>{l}</span><input name={n} placeholder={`Ej. ${ph}`} inputMode="decimal" autoComplete="off" required /></label>
          ))}
        </fieldset>
        <details className="form-more">
          <summary>Costos, riesgo y límites (opcional)</summary>
          <fieldset>
            <legend>Riesgo y costos</legend>
            {[["risk_budget", "Riesgo a asumir", "50"], ["shares_scale", "Decimales en títulos", "0"], ["slippage_pct", "Deslizamiento (%)", "0"],
              ["commission_per_trade", "Comisión por operación", "0"], ["daily_loss_so_far", "Pérdida de hoy", "0"]].map(([n, l, ph]) => (
              <label className="field" key={n}><span>{l}</span><input name={n} placeholder={`Ej. ${ph}`} inputMode="decimal" autoComplete="off" /></label>
            ))}
          </fieldset>
          <fieldset>
            <legend>Tus límites</legend>
            {[["max_risk_per_trade_pct", "Riesgo máx. por operación (%)", "1"], ["max_position_pct", "Posición máx. (%)", "25"], ["min_reward_risk", "Beneficio/riesgo mínimo", "1.5"], ["max_daily_loss_pct", "Pérdida diaria máx. (%)", "2"]].map(([n, l, ph]) => (
              <label className="field" key={n}><span>{l}</span><input name={n} placeholder={`Ej. ${ph}`} inputMode="decimal" autoComplete="off" /></label>
            ))}
          </fieldset>
        </details>
        <button type="submit" disabled={state.status === "loading"}>Evaluar</button>
      </form>
      {state.status === "error" && <p role="alert" className="error">{state.message}</p>}
      {d && (
        <>
          <p className={`notice ${d.verdict === "BLOCK" ? "warn" : ""}`} role="status"><strong>{d.verdict === "PASS" ? "APROBADA" : "BLOQUEADA"}</strong> por tus límites. Es aritmética, no una orden.</p>
          <div className="stats">
            <div className="card stat"><span className="label">Títulos</span><strong>{Number(d.shares)}</strong><span className="sub">limitado por {d.limited_by}</span></div>
            <div className="card stat"><span className="label">Valor de la posición</span><strong>{fmtAmount(d.position_value, "USD")}</strong></div>
            <div className="card stat"><span className="label">Riesgo total</span><strong>{fmtAmount(d.risk_total, "USD")}</strong></div>
            <div className="card stat"><span className="label">Beneficio/riesgo bruto / neto</span><strong>{Number(d.reward_risk_gross).toFixed(2)} / {d.reward_risk_net == null ? "—" : Number(d.reward_risk_net).toFixed(2)}</strong></div>
          </div>
          <div className="card"><h2>Límites</h2>
            <ul className="check-list">{d.checks.map((c) => (<li key={c.limit}><span className={`badge ${c.passed ? "" : "is-fail"}`}>{c.passed ? "Cumple" : "No cumple"}</span><span>{c.detail}</span></li>))}</ul></div>
          <Notes items={d.warnings} />
        </>
      )}
    </div>
  );
}

/* --------------------------------- Alertas -------------------------------- */
function Alerts({ symbols }) {
  const guard = useGuard();
  const [list, setList] = useState(null);
  const [msg, setMsg] = useState("");
  const [kind, setKind] = useState("PRICE_ABOVE");

  const fetchList = useCallback(async () => {
    try {
      return { list: await api("/api/v1/technical/alerts") };
    } catch (err) {
      return guard(err) ? null : { error: err.message };
    }
  }, [guard]);
  const apply = (r) => { if (!r) return; if (r.list) setList(r.list); else setMsg(r.error); };
  useEffect(() => {
    let alive = true;
    fetchList().then((r) => { if (alive) apply(r); });
    return () => { alive = false; };
  }, [fetchList]);
  const reload = () => fetchList().then(apply);

  async function create(e) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    const selected = (symbols ?? []).find((s) => String(s.instrument_id) === f.get("instrument_id"));
    const body = { ticker: selected?.ticker, instrument_id: selected?.instrument_id, kind, note: f.get("note") };
    if (kind === "SIGNAL") body.signal_id = f.get("signal_id"); else body.threshold = num(f.get("threshold"));
    try {
      await api("/api/v1/technical/alerts", { method: "POST", body });
      setMsg("Alerta creada.");
      reload();
    } catch (err) {
      if (!guard(err)) setMsg(err.message);
    }
  }
  async function evaluate() {
    try {
      const r = await api("/api/v1/technical/alerts/evaluate", { method: "POST", body: {} });
      setMsg(r.triggered.length ? `${plural(r.triggered.length, "alerta disparada", "alertas disparadas")}.` : "Ninguna se ha cumplido con los datos guardados.");
      reload();
    } catch (err) {
      if (!guard(err)) setMsg(err.message);
    }
  }
  async function cancel(id) {
    try { await api(`/api/v1/technical/alerts/${id}/cancel`, { method: "POST", body: {} }); reload(); } catch (err) { if (!guard(err)) setMsg(err.message); }
  }

  return (
    <div className="stack">
      <form className="card form" onSubmit={create}>
        <fieldset>
          <legend>Nueva alerta</legend>
          <label className="field"><span>Emisora</span>
            <select name="instrument_id">{(symbols ?? []).map((s) => (<option key={`${s.instrument_id}-${s.ticker}`} value={s.instrument_id}>{s.ticker} · {s.market || s.currency}</option>))}</select></label>
          <label className="field"><span>Tipo</span>
            <select value={kind} onChange={(e) => setKind(e.target.value)}>
              <option value="PRICE_ABOVE">Precio sobre</option><option value="PRICE_BELOW">Precio bajo</option><option value="SIGNAL">Señal técnica</option></select></label>
          {kind === "SIGNAL"
            ? <label className="field"><span>Señal</span><select name="signal_id">{Object.entries(SIGNALS).map(([id, label]) => (<option key={id} value={id}>{label}</option>))}</select></label>
            : <label className="field"><span>Precio</span><input name="threshold" placeholder="Ej. 150" inputMode="decimal" autoComplete="off" required /></label>}
          <label className="field"><span>Nota (opcional)</span><input name="note" maxLength={200} /></label>
        </fieldset>
        <p className="muted small">Se dispara una sola vez y se comprueba con los datos ya guardados. No envía correos ni mensajes; el aviso de Windows solo aparece si programaste la revisión en esta PC.</p>
        <div className="row-actions"><button type="submit" disabled={!symbols?.length}>Crear alerta</button><button type="button" className="ghost" onClick={evaluate}>Evaluar ahora</button>{msg && <span role="status">{msg}</span>}</div>
      </form>
      {list && list.length === 0 && <div className="card empty"><h2>Sin alertas</h2><p>Crea una para saber cuándo un precio cruza un nivel o aparece una señal.</p></div>}
      {list && list.length > 0 && (
        <section className="data-table" aria-labelledby="alerts-title">
          <div className="data-table-head"><h2 id="alerts-title">Tus alertas</h2><p className="muted small">{list.filter((a) => a.active).length} {list.filter((a) => a.active).length === 1 ? "activa" : "activas"} de {list.length}</p></div>
          <div className="tablewrap">
            <table aria-labelledby="alerts-title">
              <thead><tr><th scope="col">Emisora</th><th scope="col">Condición</th><th scope="col">Estado</th><th scope="col" className="col-wide">Detalle</th><th scope="col"><span className="sr">Acción</span></th></tr></thead>
              <tbody>
                {list.map((a) => {
                  const t = a.triggered_detail;
                  const detail = !a.triggered_at ? "" : t.price ? `${fmtQuote(t.price, a.currency)} (${providerLabel(t.provider)}, hace ${fmtAge(t.age_hours)}${t.stale ? ", dato viejo" : ""})${t.split_ratio ? `. Umbral ajustado por un split a ${fmtQuote(t.threshold, a.currency)}` : ""}${t.possible_split_since ? `. Difiere mucho del cierre del ${fmtDay(t.possible_split_since)}: revisa si hubo un split` : ""}` : t.rule;
                  return (
                    <tr key={a.id}>
                      <th scope="row">{a.ticker}</th>
                      <td>{a.kind === "SIGNAL" ? `Señal: ${SIGNALS[a.signal_id] ?? a.signal_id}` : `Precio ${a.kind === "PRICE_ABOVE" ? "≥" : "≤"} ${fmtQuote(a.threshold, a.currency)}`}{a.current_threshold !== a.threshold && <small className="src">Tras un split equivale a {fmtQuote(a.current_threshold, a.currency)}</small>}{a.note && <small className="src">{a.note}</small>}{detail && <small className="src col-narrow">{detail}</small>}</td>
                      <td><span className={`badge ${a.triggered_at ? "is-on" : ""}`}>{a.triggered_at ? "Disparada" : a.active ? "Activa" : "Cancelada"}</span></td>
                      <td className="col-wide">{detail}</td>
                      <td className="row-action">{a.active && <button type="button" className="quiet" aria-label={`Cancelar alerta de ${a.ticker}`} onClick={() => cancel(a.id)}>Cancelar</button>}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </div>
  );
}

/* -------------------------------- Liquidez -------------------------------- */
const fmtInt = (v) => (v == null ? "—" : Number(v).toLocaleString("es-MX", { maximumFractionDigits: 0 }));
// Aquí siempre hay títulos: un 0 es el redondeo del servidor, así que se dice «menos de».
const fmtPct = (v) => (v == null ? "—" : Number(v) < 0.00001 ? "< 0.001 %" : `${(Number(v) * 100).toLocaleString("es-MX", { maximumFractionDigits: 3 })} %`);

const daysToTrade = (r) => { const d = Number(r.position?.days_to_trade_at_participation ?? 0); return d < 0.01 ? "< 0.01" : d.toFixed(2); };

function SpreadCell({ s }) {
  if (!s || s.bps == null) return <span className="muted">no evaluable</span>;
  return s.resolvable ? <>{Number(s.bps).toFixed(1)} pb <span className="muted">(±{Number(s.se_bps).toFixed(1)})</span></> : <span className="muted" title={s.note}>≈ 0 (no distinguible)</span>;
}

function Liquidity({ ticker, instrumentId }) {
  const guard = useGuard();
  const [port, setPort] = useState({ status: "loading" });
  const [qty, setQty] = useState("100");
  const [one, setOne] = useState({ status: "idle" });

  useEffect(() => {
    let alive = true;
    api("/api/v1/technical/liquidity/portfolio")
      .then((data) => alive && setPort({ status: "ready", data }))
      .catch((err) => { if (alive && !guard(err)) setPort({ status: "error", message: err.message }); });
    return () => { alive = false; };
  }, [guard]);

  async function check(e) {
    e.preventDefault();
    setOne({ status: "loading" });
    try {
      const q = num(qty);
      setOne({ status: "ready", data: await api(`/api/v1/technical/liquidity?ticker=${encodeURIComponent(ticker)}&instrument_id=${encodeURIComponent(instrumentId)}${q ? `&quantity=${encodeURIComponent(q)}` : ""}`) });
    } catch (err) {
      if (!guard(err)) setOne({ status: "error", message: err.message });
    }
  }

  const d = port.data;
  const o = one.data;
  return (
    <div className="stack">
      <section className="data-table" aria-labelledby="liq-title">
        <div className="data-table-head">
          <h2 id="liq-title">Liquidez de tu cartera</h2>
          {d && <p className="muted small">{d.summary.positions} posiciones, {d.summary.evaluable} evaluables · {d.summary.size_high} con tamaño alto, {d.summary.size_visible} con tamaño visible · volumen en USD</p>}
        </div>
        {port.status === "loading" && <p role="status">Cargando…</p>}
        {port.status === "error" && <p role="alert" className="error">{port.message}</p>}
        {d && (
          <>
            <div className="tablewrap">
              <table aria-labelledby="liq-title">
                <thead><tr><th scope="col">Emisora</th><th scope="col">Liquidez</th><th scope="col" className="num col-wide">Volumen diario</th><th scope="col" className="num">Tu posición / volumen</th><th scope="col" className="num col-wide">Días para operarla</th><th scope="col" className="col-wide">Spread estimado</th></tr></thead>
                <tbody>
                  {d.rows.map((r) => (
                    <tr key={r.ticker}>
                      <th scope="row">{r.ticker}</th>
                      <td className="liq-tier">{r.evaluable ? r.tier : <span className="muted">sin datos{r.reason && <small className="src">{r.reason}</small>}</span>}{r.evaluable && <small className="src col-narrow">spread <SpreadCell s={r.spread_estimate} /></small>}</td>
                      <td className="num col-wide">{r.evaluable ? fmtExact(r.dollar_adv, "USD") : "—"}</td>
                      <td className="num">{r.evaluable ? fmtPct(r.position?.share_of_adv) : "—"}{r.evaluable && <><small className="src col-narrow">{fmtExact(r.dollar_adv, "USD")} al día</small><small className="src col-narrow">{daysToTrade(r)} días</small></>}</td>
                      <td className="num col-wide">{r.evaluable ? daysToTrade(r) : "—"}</td>
                      <td className="col-wide">{r.evaluable ? <SpreadCell s={r.spread_estimate} /> : "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <p className="muted small">Compara cada posición con el volumen promedio de 20 días, estimado con cierres diarios porque no hay libro de órdenes. «Días para operarla» supone usar como máximo {Math.round(d.participation_assumed * 100)} % del volumen diario. {d.disclaimer}</p>
          </>
        )}
      </section>

      <form className="card liq-form" onSubmit={check} aria-label="Consulta de orden hipotética">
        <h2>Probar una orden de {ticker || "—"}</h2>
        <div className="row-actions">
          <label htmlFor="liq-qty">Títulos</label>
          <input id="liq-qty" value={qty} onChange={(e) => setQty(e.target.value)} inputMode="decimal" />
          <button type="submit" disabled={!ticker || one.status === "loading"}>Calcular</button>
        </div>
        {one.status === "error" && <p role="alert" className="error">{one.message}</p>}
        {o && !o.evaluable && <p>{o.reason}</p>}
        {o && o.evaluable && (
          <ul className="pending-list">
            <li>Volumen diario promedio: {fmtInt(o.adv_shares)} títulos ({fmtExact(o.dollar_adv, "USD")} USD) · liquidez {o.tier}.</li>
            {o.position && <li>Esa cantidad es {fmtPct(o.position.share_of_adv)} del volumen diario (tamaño {o.position.size_flag}); tardarías ≈ {o.position.days_to_trade_at_participation} días con {Math.round(o.position.participation_assumed * 100)} % de participación.</li>}
            {o.position?.impact_sqrt_bps != null && <li>Impacto aproximado (raíz cuadrada, coeficiente 1): ≈ {o.position.impact_sqrt_bps} pb. Es un orden de magnitud, no una predicción de costo.</li>}
            <li>Spread: <SpreadCell s={o.spread_estimate} /> en {o.spread_estimate.window_days} días.</li>
            <li className="muted">{o.caveats.join(" ")}</li>
          </ul>
        )}
      </form>
    </div>
  );
}

/* ---------------------------------- Raíz ---------------------------------- */
const RUN_STATUS = { completed: "finalizada", partial: "finalizada con errores", failed: "falló", interrupted: "interrumpida; puedes volver a intentarlo" };
const RESULT_STATUS = { updated: "actualizada", unchanged: "sin cambios" };

/** Última actualización de la cartera: una línea, con el resultado de cada emisora plegado. */
function RefreshStatus({ run }) {
  const text = run.status === "running"
    ? `Actualizando: ${run.results.length} de ${run.total} emisoras.`
    : `Última actualización: ${fmtDateTime(run.finished_at || run.started_at)}, ${RUN_STATUS[run.status] ?? run.status}.`;
  const warn = run.status === "partial" || run.status === "failed" || run.status === "interrupted";
  return (
    <div className={`notice refresh-status ${warn ? "warn" : ""}`}>
      <span role="status">{text}</span>
      {run.results?.length > 0 && <details><summary>Ver resultado por emisora</summary><ul>{run.results.map((r, i) => <li key={`${r.ticker}-${i}`}>{r.ticker}: {RESULT_STATUS[r.status] ?? `error: ${r.message}`}{r.last_bar && ` · ${providerLabel(r.provider)} · última vela del ${fmtDay(r.last_bar)}`}</li>)}</ul></details>}
    </div>
  );
}

export default function Terminal({ askedTicker = "", askedTab = "" }) {
  const guard = useGuard();
  const [tab, setTab] = useState(TABS.some(([key]) => key === askedTab) ? askedTab : "daily");
  const [symbols, setSymbols] = useState(null);
  const [selectedId, setSelectedId] = useState("");
  const [historyVersion, setHistoryVersion] = useState(0);
  const [refreshRun, setRefreshRun] = useState(null);
  const [refreshError, setRefreshError] = useState("");
  const previousRefresh = useRef(null);
  const selected = symbols?.find((s) => String(s.instrument_id) === selectedId);
  const ticker = selected?.ticker ?? "";

  useEffect(() => {
    let alive = true;
    api("/api/v1/technical/symbols")
      .then((s) => {
        if (!alive) return;
        setSymbols(s);
        const asked = s.find((x) => x.ticker.toUpperCase() === askedTicker);
        setSelectedId((cur) => cur || String((asked ?? s.find((x) => x.held && x.bars > 0) ?? s.find((x) => x.bars > 0) ?? s[0])?.instrument_id ?? ""));
      })
      .catch((err) => { if (alive) guard(err); });
    return () => { alive = false; };
  }, [guard, askedTicker]);

  useEffect(() => {
    let active = true;
    let timer;
    const poll = async () => {
      try {
        const run = await api("/api/v1/technical/portfolio-history-refresh");
        if (!active) return;
        if (previousRefresh.current?.status === "running" && run?.status !== "running") setHistoryVersion((v) => v + 1);
        previousRefresh.current = run;
        setRefreshRun(run);
        timer = setTimeout(poll, run?.status === "running" ? 2500 : 30000);
      } catch (error) { if (active && !guard(error)) setRefreshError(error.message); }
    };
    poll();
    return () => { active = false; clearTimeout(timer); };
  }, [guard, refreshRun?.id]);

  async function refreshPortfolio() {
    setRefreshError("");
    try { const run = await api("/api/v1/technical/portfolio-history-refresh", { method: "POST", body: {} }); previousRefresh.current = run; setRefreshRun(run); }
    catch (error) {
      if (error.status === 409) {
        try { const run = await api("/api/v1/technical/portfolio-history-refresh"); previousRefresh.current = run; setRefreshRun(run); }
        catch (lookupError) { if (!guard(lookupError)) setRefreshError(lookupError.message); }
      } else if (!guard(error)) setRefreshError(error.message);
    }
  }

  return (
    <main className="wrap">
      <header className="top">
        <div>
          <h1>Terminal técnica</h1>
          <p className="muted">Indicadores y señales sobre cierres diarios. No es tiempo real ni asesoría de inversión.</p>
        </div>
        {tab === "daily" && <button type="button" className="ghost" onClick={refreshPortfolio} disabled={refreshRun?.status === "running"}>{refreshRun?.status === "running" ? "Actualizando…" : "Actualizar acciones de mi cartera"}</button>}
      </header>
      <div className="technical-toolbar">
        <div className="technical-symbol">
          <label htmlFor="sym">Emisora</label>
          <select id="sym" value={selectedId} onChange={(e) => setSelectedId(e.target.value)}>
            {[["En cartera", true], ["Otras", false]].map(([label, held]) => {
              const items = (symbols ?? []).filter((s) => Boolean(s.held) === held);
              return items.length > 0 && <optgroup key={label} label={label}>{items.map((s) => (<option key={`${s.instrument_id}-${s.ticker}`} value={s.instrument_id}>{s.ticker}{s.bars ? "" : " (sin historial)"}</option>))}</optgroup>;
            })}
          </select>
          <SymbolSearch symbols={symbols} onSelect={(id) => setSelectedId(String(id))} onLoaded={async (id) => {
            const updated = await api("/api/v1/technical/symbols");
            setSymbols(updated); setSelectedId(String(id)); setHistoryVersion((v) => v + 1);
          }} />
        </div>
        <div role="tablist" aria-label="Secciones">
          {TABS.map(([k, l]) => (<button key={k} role="tab" aria-selected={tab === k} onClick={() => setTab(k)}>{l}</button>))}
        </div>
      </div>
      {tab === "daily" && <>
        {refreshError && <p className="error" role="alert">{refreshError}</p>}
        {refreshRun && <RefreshStatus run={refreshRun} />}
        <MotionPanel className="technical-workspace"><Explorer symbols={symbols} selectedId={selectedId} refreshVersion={historyVersion} onSelect={(id) => setSelectedId(String(id))} /><Daily key={selectedId} refreshVersion={historyVersion} ticker={ticker} instrumentId={selectedId} currency={selected?.currency} symbols={symbols} /></MotionPanel>
      </>}
      {tab === "intraday" && <MotionPanel><Intraday key={selectedId} ticker={ticker} instrumentId={selectedId} /></MotionPanel>}
      {tab === "compare" && <MotionPanel><Compare ticker={ticker} symbols={symbols} /></MotionPanel>}
      {tab === "plan" && <MotionPanel><Plan /></MotionPanel>}
      {tab === "alerts" && <MotionPanel><Alerts symbols={symbols} /></MotionPanel>}
      {tab === "liquidity" && <MotionPanel><Liquidity key={selectedId} ticker={ticker} instrumentId={selectedId} /></MotionPanel>}
    </main>
  );
}
