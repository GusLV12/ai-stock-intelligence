"use client";

import { useEffect, useRef, useState } from "react";
import { AreaSeries, createChart, LineSeries, LineType } from "lightweight-charts";
import { fmtDay } from "./api";
import { chartOptions, chartPalette } from "./chartTheme";
import { useResolvedTheme } from "./theme";

const RANGES = [["3M", 3], ["6M", 6], ["1A", 12], ["Todo", null]];

function monthsBefore(day, months) {
  const date = new Date(`${day}T00:00:00Z`);
  date.setUTCMonth(date.getUTCMonth() - months);
  return date.toISOString().slice(0, 10);
}

/** Verde si termina el periodo igual o arriba de como empezó. */
function trendOf(rows, from) {
  const seen = rows.filter((r) => r.value != null && (!from || r.time >= from));
  return seen.length && seen.at(-1).value < seen[0].value ? "down" : "up";
}

/** Qué periodos tiene sentido ofrecer: los que recortan algo, y «Todo». */
function usefulRanges(first, last) {
  const found = RANGES.filter(([, months]) => months == null || monthsBefore(last, months) > first);
  return found.length > 1 ? found : [];
}

/** Hasta qué día llega lo que dice la leyenda; si las series terminan en días distintos, cuál en cada uno. */
function lastDay(series) {
  const ends = new Map();
  for (const s of series) {
    const end = s.rows.findLast((r) => r.value != null)?.time;
    if (end) ends.set(end, [...(ends.get(end) ?? []), s.name]);
  }
  if (ends.size === 1) return `Al ${fmtDay([...ends.keys()][0])}.`;
  return `${[...ends].map(([day, names]) => `${names.join(", ")}: al ${fmtDay(day)}`).join(". ")}.`;
}

/**
 * Gráfica de líneas de la app. `series` debe ser estable (useMemo): [{ name, tone, rows, area?, dashed?, stepped?, dots?, width? }],
 * con `rows` de { time, value } en orden y `tone` de chartTheme; `tone: "trend"` es verde o rojo según cambie en el periodo elegido. La leyenda muestra el último valor o el del día señalado.
 * Es fija: la rueda del ratón desplaza la página; el periodo se elige con los botones.
 */
export default function LineChart({ series, label, format, axis = format, height = 300, ranges = false }) {
  const theme = useResolvedTheme();
  const box = useRef(null);
  const apply = useRef(() => {});
  const [chosen, setChosen] = useState("Todo");
  const [hover, setHover] = useState(null);
  const days = series.flatMap((s) => (s.rows.length ? [s.rows[0].time, s.rows.at(-1).time] : [])).sort();
  const [first, last] = [days[0], days.at(-1)];
  const options = ranges && first ? usefulRanges(first, last) : [];
  const months = options.find(([name]) => name === chosen)?.[1] ?? null;

  const from = months == null ? null : monthsBefore(last, months);
  const tones = series.map((s) => (s.tone === "trend" ? trendOf(s.rows, from) : s.tone)).join();

  useEffect(() => {
    const node = box.current;
    const p = chartPalette();
    const chart = createChart(node, { ...chartOptions(p, height), width: node.clientWidth, handleScroll: false, handleScale: false });
    const colors = tones.split(",").map((tone) => p[tone]);
    const drawn = series.map((s, i) => {
      const color = colors[i];
      const common = {
        lineWidth: s.width ?? 2, lineStyle: s.dashed ? 2 : 0, lineType: s.stepped ? LineType.WithSteps : LineType.Simple,
        priceLineVisible: false, lastValueVisible: false, crosshairMarkerRadius: 4, pointMarkersVisible: Boolean(s.dots),
        priceFormat: { type: "custom", minMove: 0.01, formatter: axis },
      };
      const line = s.area
        ? chart.addSeries(AreaSeries, { ...common, lineColor: color, topColor: `${color}40`, bottomColor: `${color}00` })
        : chart.addSeries(LineSeries, { ...common, color });
      line.setData(s.rows);
      return line;
    });
    chart.subscribeCrosshairMove((e) => setHover(e.time ? { time: e.time, values: drawn.map((line) => e.seriesData.get(line)?.value ?? null) } : null));
    const fit = () => apply.current(chart);
    fit();
    const observer = new ResizeObserver(() => { chart.applyOptions({ width: node.clientWidth }); fit(); });
    observer.observe(node);
    node.chart = chart;
    return () => { observer.disconnect(); node.chart = null; chart.remove(); setHover(null); };
  }, [series, tones, theme, height, axis]);

  useEffect(() => {
    apply.current = (chart) => {
      if (from == null) chart.timeScale().fitContent();
      else chart.timeScale().setVisibleRange({ from, to: last });
    };
    if (box.current.chart) apply.current(box.current.chart);
  }, [from, last, series, tones, theme, height, axis]);

  return <div className="line-chart">
    <div className="line-chart-head">
      <ul className="line-chart-key">
        {series.map((s, i) => {
          const value = hover ? hover.values[i] : s.rows.findLast((r) => r.value != null)?.value;
          return <li key={s.name}><i className={s.dashed ? "dashed" : undefined} style={{ color: `var(--chart-${tones.split(",")[i]})` }} aria-hidden="true" />{s.name} <b>{value == null ? "—" : format(value)}</b></li>;
        })}
      </ul>
      {options.length > 0 && <div className="segmented" role="group" aria-label="Periodo de la gráfica">
        {options.map(([name]) => <button key={name} type="button" aria-pressed={(months == null ? "Todo" : chosen) === name} onClick={() => setChosen(name)}>{name}</button>)}
      </div>}
    </div>
    <div ref={box} className="chartbox plain" role="img" aria-label={label} />
    <p className="muted small line-chart-day">{hover ? fmtDay(hover.time) : `${lastDay(series)} Señala un punto para ver otro día.`}</p>
  </div>;
}
