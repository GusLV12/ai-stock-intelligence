"use client";

import { useEffect, useRef, useState } from "react";
import { createChart, LineSeries } from "lightweight-charts";
import { api, fmtDay, fmtSigned, providerLabel, signClass } from "../lib/api";
import { chartOptions, chartPalette } from "../lib/chartTheme";
import Icon from "../lib/Icon";
import Loading from "../lib/Loading";
import { useResolvedTheme } from "../lib/theme";

const PERIODS = [["1m", "1 mes"], ["6m", "6 meses"], ["ytd", "Este año"], ["1y", "1 año"], ["3y", "3 años"], ["5y", "5 años"]];
const pct = (v) => fmtSigned(v, "%");
/** Cada emisora conserva su color aunque se quiten otras; el índice va siempre con línea punteada. */
const colorOf = (row, slots) => (row.index ? "var(--fg)" : `var(--compare-${slots.indexOf(row.ticker) + 1})`);

function Chart({ data, slots, onHover }) {
  const theme = useResolvedTheme();
  const ref = useRef(null);
  useEffect(() => {
    const box = ref.current;
    const p = chartPalette();
    // Gráfico fijo: la rueda del ratón debe desplazar la página. El periodo se elige arriba.
    const chart = createChart(box, { ...chartOptions(p, 380), width: box.clientWidth, handleScroll: false, handleScale: false });
    const lines = data.rows.map((row) => {
      const line = chart.addSeries(LineSeries, {
        color: row.index ? p.text : p.compare[slots.indexOf(row.ticker)], lineStyle: row.index ? 2 : 0, lineWidth: 2, title: row.ticker, priceLineVisible: false,
        priceFormat: { type: "custom", minMove: 0.01, formatter: (v) => `${v.toLocaleString("es-MX", { maximumFractionDigits: 1 })}%` },
      });
      line.setData(data.days.map((time, i) => ({ time, value: row.points[i] })));
      return line;
    });
    lines[0]?.createPriceLine({ price: 0, color: p.text, lineWidth: 1, lineStyle: 1, axisLabelVisible: false, title: "" });
    chart.timeScale().fitContent();
    const position = new Map(data.days.map((day, i) => [day, i]));
    chart.subscribeCrosshairMove((e) => onHover(position.get(e.time) ?? null));
    const observer = new ResizeObserver(() => { chart.applyOptions({ width: box.clientWidth }); chart.timeScale().fitContent(); });
    observer.observe(box);
    return () => { observer.disconnect(); chart.remove(); };
  }, [data, slots, onHover, theme]);
  return <div ref={ref} className="chartbox" role="img" aria-label="Cambio en porcentaje de cada emisora desde el inicio del periodo" />;
}

/** Hasta cuatro emisoras y el S&P 500 desde el mismo día. La primera es la que está elegida arriba. */
export default function Compare({ ticker, symbols }) {
  const [extras, setExtras] = useState(["", "", ""]);
  const [period, setPeriod] = useState("1y");
  const [dividends, setDividends] = useState(true);
  const [index, setIndex] = useState(true);
  const [state, setState] = useState(null);
  const [error, setError] = useState("");
  const [hover, setHover] = useState(null);
  const others = extras.map((t) => (t === ticker ? "" : t));
  const wanted = [ticker, ...others].join(",");

  useEffect(() => {
    if (!ticker) return undefined;
    let alive = true;
    api(`/api/v1/technical/compare?tickers=${encodeURIComponent(wanted)}&period=${period}&dividends=${Number(dividends)}&index=${Number(index)}`)
      .then((data) => { if (alive) { setState({ data, slots: wanted.split(",") }); setHover(null); setError(""); } })
      .catch((e) => { if (alive) setError(e.message); });
    return () => { alive = false; };
  }, [ticker, wanted, period, dividends, index]);

  function add(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const value = new FormData(form).get("other").trim().toUpperCase();
    if (value && value !== ticker && !others.includes(value)) {
      const free = others.indexOf("");
      setExtras(others.map((t, i) => (i === free ? value : t)));
    }
    form.reset();
  }
  const remove = (name) => setExtras(others.map((t) => (t === name ? "" : t)));
  const { data, slots } = state ?? {};
  const at = hover ?? (data?.days.length ?? 0) - 1;
  const full = !others.includes("");
  const removeButton = (name) => others.includes(name) && <button type="button" className="ghost symbol-star" aria-label={`Quitar ${name}`} title="Quitar" onClick={() => remove(name)}><Icon name="close" /></button>;

  return <section className="card compare" aria-labelledby="compare-title">
    <div>
      <h2 id="compare-title">Comparar emisoras</h2>
      <p className="muted small">Todas parten de 0 % el mismo día. Es lo que ya pasó con cada precio, no el resultado de tus compras ni una predicción.</p>
    </div>
    <div className="compare-controls">
      <form onSubmit={add}>
        <label htmlFor="compare-other">Agregar</label>
        <input id="compare-other" name="other" list="compare-symbols" required maxLength={20} autoCapitalize="characters" autoComplete="off" disabled={full} placeholder={full ? "Máximo 4" : "Ej. AMD"} />
        <datalist id="compare-symbols">{(symbols ?? []).filter((s) => s.bars > 0).map((s) => <option key={s.instrument_id} value={s.ticker} />)}</datalist>
        <button type="submit" disabled={full}>Comparar</button>
      </form>
      <div className="segmented" role="group" aria-label="Periodo">
        {PERIODS.map(([value, label]) => <button key={value} type="button" aria-pressed={period === value} onClick={() => setPeriod(value)}>{label}</button>)}
      </div>
      <label className="check"><input type="checkbox" checked={index} onChange={(e) => setIndex(e.target.checked)} /> S&amp;P 500</label>
      <label className="check"><input type="checkbox" checked={dividends} onChange={(e) => setDividends(e.target.checked)} /> Con dividendos</label>
    </div>
    {error && <p role="alert" className="error">{error}</p>}
    {!state && !error && <Loading rows={[380]} />}
    {data?.missing.length > 0 && <ul className="notice warn compare-missing">{data.missing.map((m) => <li key={m.ticker}><span><strong>{m.ticker}</strong>: {m.reason}</span>{removeButton(m.ticker)}</li>)}</ul>}
    {data?.reason && <p className="muted">{data.reason}</p>}
    {data?.rows.length > 0 && <>
      <Chart data={data} slots={slots} onHover={setHover} />
      <div className="data-table"><div className="tablewrap"><table>
        <caption className="sr">Cambio de cada emisora en el periodo</caption>
        <thead><tr>
          <th scope="col">Emisora</th><th scope="col" className="num">{hover == null ? "Cambio" : `Al ${fmtDay(data.days[at])}`}</th>
          <th scope="col" className="num col-wide">Por año</th><th scope="col" className="num">Mayor caída</th><th scope="col"><span className="sr">Quitar</span></th>
        </tr></thead>
        <tbody>{data.rows.map((r) => <tr key={r.ticker}>
          <th scope="row"><span className={`compare-key${r.index ? " dashed" : ""}`} style={{ borderColor: colorOf(r, slots) }} aria-hidden="true" />{r.ticker}{r.index && <small className="src">S&amp;P 500</small>}</th>
          <td className={`num ${signClass(r.points[at])}`}>{pct(hover == null ? r.change_pct : r.points[at])}{r.annual_pct != null && <small className="src col-narrow"><span className="nowrap">{pct(r.annual_pct)}</span> <span className="nowrap">al año</span></small>}</td>
          <td className="num col-wide">{pct(r.annual_pct)}</td>
          <td className="num">{pct(r.drawdown_pct)}</td>
          <td className="num">{removeButton(r.ticker)}</td>
        </tr>)}</tbody>
      </table></div></div>
      <p className="muted small">
        Del {fmtDay(data.days[0])} al {fmtDay(data.days.at(-1))}, con cierres de {[...new Set(data.rows.map((r) => r.provider).filter(Boolean).map(providerLabel))].join(" y ")}
        {dividends ? " y los dividendos reinvertidos, antes de impuestos" : ", sin contar dividendos"}. Cada una en su moneda. La mayor caída va del punto más alto al más bajo que le siguió.
        {!data.full && ` El periodo es más corto que el elegido: el historial común empieza con ${data.starts_late}.`}
        {data.ends_early && ` Termina con el último cierre de ${data.ends_early}; las demás tienen datos posteriores.`}
        {data.holes && " Faltan más de siete días seguidos de cierres en alguna, y la línea los salta."}
      </p>
    </>}
  </section>;
}
