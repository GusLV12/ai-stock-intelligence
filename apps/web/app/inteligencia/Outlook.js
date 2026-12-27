"use client";

import { useEffect, useRef, useState } from "react";
import { api, fmtDay, fmtSigned, numText, plural, providerLabel } from "../lib/api";
import Loading from "../lib/Loading";
import { Provenance, Stat, usd, useGuard } from "./shared";

const MONTHS = [[3, "3 meses"], [6, "6 meses"], [12, "1 año"], [24, "2 años"]];
const YEARS = [[1, "1 año"], [3, "3 años"], [5, "5 años"]];
const HEIGHT = 300;
const PAD = { top: 14, right: 78, bottom: 26, left: 8 };
/** 0.483 → "48 de cada 100": con sorteos no tiene sentido dar decimales. */
const share = (v) => {
  const n = Number(v) * 100;
  if (n > 0 && n < 1) return "menos de 1 de cada 100";
  if (n > 99 && n < 100) return "más de 99 de cada 100";
  return `${Math.round(n)} de cada 100`;
};
const short = (v) => Number(v).toLocaleString("es-MX", { maximumFractionDigits: 0 });
const change = (value, start) => fmtSigned((Number(value) / Number(start) - 1) * 100, "%");
const when = (m) => (m === 0 ? "Hoy" : `En ${plural(m, "mes", "meses")}`);

/** Abanico: banda clara, 8 de cada 10 caminos; banda oscura, la mitad; línea, el central. */
function Fan({ path }) {
  const box = useRef(null);
  const [width, setWidth] = useState(0);
  const [at, setAt] = useState(null);
  useEffect(() => {
    const observer = new ResizeObserver(([entry]) => setWidth(Math.floor(entry.contentRect.width)));
    observer.observe(box.current);
    return () => observer.disconnect();
  }, []);
  const rows = path.map((p) => ({ month: p.month, ...Object.fromEntries(["p10", "p25", "p50", "p75", "p90"].map((k) => [k, Number(p[k])])) }));
  const low = Math.min(...rows.map((r) => r.p10)), high = Math.max(...rows.map((r) => r.p90));
  const last = rows.length - 1, inner = Math.max(width - PAD.left - PAD.right, 1);
  const x = (i) => PAD.left + (inner * i) / last;
  const y = (v) => PAD.top + (HEIGHT - PAD.top - PAD.bottom) * (1 - (v - low) / (high - low || 1));
  const line = (key) => rows.map((r, i) => `${x(i)},${y(r[key])}`);
  const band = (top, bottom) => `M${line(top).join("L")}L${line(bottom).reverse().join("L")}Z`;
  const step = last > 12 ? 6 : last > 6 ? 3 : 1;
  const move = (e) => setAt(Math.min(last, Math.max(0, Math.round(((e.clientX - box.current.getBoundingClientRect().left - PAD.left) / inner) * last))));
  const row = rows[at ?? last];
  return (
    <figure className="fan">
      <figcaption>
        <span className="fan-legend"><i className="fan-key outer" aria-hidden="true" />8 de cada 10 caminos</span>
        <span className="fan-legend"><i className="fan-key inner" aria-hidden="true" />La mitad de los caminos</span>
        <span className="fan-legend"><i className="fan-key middle" aria-hidden="true" />Camino central</span>
      </figcaption>
      <div ref={box} onPointerMove={move} onPointerDown={move} onPointerLeave={(e) => { if (e.pointerType === "mouse") setAt(null); }}>
        {width > 0 && (
          <svg width={width} height={HEIGHT} role="img" aria-label="Rango del valor de tu cartera mes por mes, en dólares">
            <path className="fan-outer" d={band("p90", "p10")} />
            <path className="fan-inner" d={band("p75", "p25")} />
            <line className="fan-today" x1={x(0)} x2={x(last)} y1={y(rows[0].p50)} y2={y(rows[0].p50)} />
            <path className="fan-middle" d={`M${line("p50").join("L")}`} />
            {at != null && <g><line className="fan-cursor" x1={x(at)} x2={x(at)} y1={PAD.top} y2={HEIGHT - PAD.bottom} /><circle className="fan-dot" cx={x(at)} cy={y(row.p50)} r="4" /></g>}
            {["p90", "p50", "p10"].map((k) => <text key={k} x={x(last) + 8} y={y(rows[last][k])} dominantBaseline="middle">{short(rows[last][k])}</text>)}
            {rows.map((r, i) => i % step === 0 && <text key={r.month} x={x(i)} y={HEIGHT - 6} textAnchor={i === 0 ? "start" : "middle"}>{i === 0 ? "Hoy" : `${r.month} m`}</text>)}
          </svg>
        )}
      </div>
      <p className="muted small fan-read">{when(row.month)}: {row.month === 0 ? usd(row.p50) : `8 de cada 10 caminos entre ${usd(row.p10)} y ${usd(row.p90)}; el central, ${usd(row.p50)}`}.</p>
    </figure>
  );
}

function verdict(t) {
  if (t.tests === 0) return "No hay historial suficiente para probarlo";
  if (t.fits == null) return "Son muy pocas veces para juzgarlo";
  if (t.fits) return "Cuadra con lo esperado";
  return t.inside / t.tests < 0.8 ? "Se quedó corto: no te fíes de este rango" : "Salió más ancho de lo necesario";
}

function Tests({ items }) {
  return (
    <section className="card stack" aria-labelledby="outlook-tests">
      <h2 id="outlook-tests">¿Ha acertado este rango?</h2>
      <p className="muted small">En cada fecha pasada se armó el rango solo con los días anteriores y se comparó con lo que ocurrió después. Debería acertar cerca de 8 de cada 10 veces.</p>
      <div className="tablewrap"><table className="outlook-table">
        <caption className="sr">Prueba del rango con el pasado</caption>
        <thead><tr><th scope="col">Plazo</th><th scope="col" className="num">Dentro</th><th scope="col" className="num">Peor</th><th scope="col" className="num">Mejor</th></tr></thead>
        <tbody>{items.map((t) => (
          <tr key={t.months}><th scope="row">{plural(t.months, "mes", "meses")}<small className="src">{verdict(t)}</small></th>
            <td className="num">{t.tests ? `${t.inside} de ${t.tests}` : "—"}</td><td className="num">{t.tests ? t.below : "—"}</td><td className="num">{t.tests ? t.above : "—"}</td></tr>
        ))}</tbody>
      </table></div>
      <p className="muted small">Los plazos más largos no se pueden probar: el historial solo contiene unos pocos. La prueba usa las acciones que tienes hoy, así que es más favorable que haberla hecho entonces.</p>
    </section>
  );
}

function Result({ d }) {
  const last = d.path.at(-1), h = d.history;
  return (
    <>
      <p className="notice warn" role="note">{d.note}</p>
      <div className="stats">
        <Stat label="Rango en el que caen 8 de cada 10" value={`${short(last.p10)} a ${short(last.p90)} USD`} sub={`de ${change(last.p10, d.value_usd)} a ${change(last.p90, d.value_usd)} sobre los ${usd(d.value_usd)} de hoy`} />
        <Stat label="Terminan perdiendo" value={share(d.loss_share)} sub={`caminos, ${when(d.months).toLowerCase()}`} />
        <Stat label={`En algún momento caen ${Number(d.fall_limit_pct)}% o más`} value={share(d.fall_share)} sub={d.fall_limit_is_policy ? "el límite de tu política" : "pon tu propio límite en la política, en Exposición"} />
        <Stat label="Uno de los peores casos" value={usd(d.worst_5_usd)} sub={`${change(d.worst_5_usd, d.value_usd)}: 5 de cada 100 terminan ahí o peor`} />
      </div>
      <section className="card" aria-label="Rango mes por mes">
        <Fan path={d.path} />
        <details className="report-changes">
          <summary>Ver mes por mes</summary>
          <div className="tablewrap" tabIndex={0} role="region" aria-label="Rango mes por mes, con desplazamiento"><table className="outlook-table">
            <caption className="sr">Valor de la cartera en cada mes, en USD</caption>
            <thead><tr><th scope="col">Mes</th><th scope="col" className="num">Bajo</th><th scope="col" className="num">Central</th><th scope="col" className="num">Alto</th></tr></thead>
            <tbody>{d.path.map((p) => <tr key={p.month}><th scope="row">{p.month || "Hoy"}</th>{["p10", "p50", "p90"].map((k) => <td key={k} className="num">{short(p[k])}</td>)}</tr>)}</tbody>
          </table></div>
        </details>
      </section>
      <Tests items={d.backtests} />
      <p className="muted small">
        Son {short(d.paths)} caminos armados con meses reales de tu cartera de hoy, del {fmtDay(h.from)} al {fmtDay(h.to)} ({short(h.days)} días, cierres de {h.providers.map(providerLabel).join(" y ")}).
        El promedio de ganancia de esos años no se usa; en su lugar va el rendimiento que supones. No incluye aportaciones, comisiones, impuestos, dividendos ni cambios del dólar.
        {h.starts_late && ` El historial empieza con ${h.starts_late}, la más reciente de tus emisoras.`}
        {h.without_history.length > 0 && ` Sin un año de cierres: ${h.without_history.join(", ")}; se supone que se mueven como las demás.`}
      </p>
    </>
  );
}

/** Escenario probabilístico: va en su propia pestaña, separado de los cambios supuestos de «Escenarios». */
export default function Outlook() {
  const guard = useGuard();
  const [months, setMonths] = useState(12);
  const [years, setYears] = useState(5);
  const [annual, setAnnual] = useState("0");
  const [data, setData] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let alive = true;
    api(`/api/v1/portfolio/outlook?months=${months}&years=${years}&annual_pct=${encodeURIComponent(annual)}`)
      .then((d) => { if (alive) { setData(d); setError(""); } })
      .catch((e) => { if (alive && !guard(e)) { setError(e.message); setData(null); } });
    return () => { alive = false; };
  }, [months, years, annual, guard]);

  return (
    <div className="stack">
      <section className="card outlook-controls" aria-labelledby="outlook-title">
        <h2 id="outlook-title">¿Entre cuánto y cuánto podría valer tu cartera?</h2>
        <p className="muted">Toma lo que tienes hoy y lo mueve como se movió en el pasado, miles de veces y en distinto orden.</p>
        <div className="segmented" role="group" aria-label="Plazo">{MONTHS.map(([v, label]) => <button key={v} type="button" aria-pressed={months === v} onClick={() => setMonths(v)}>{label}</button>)}</div>
        <div className="outlook-more">
          <label className="field"><span>Historial usado</span><select value={years} onChange={(e) => setYears(Number(e.target.value))}>{YEARS.map(([v, label]) => <option key={v} value={v}>{label}</option>)}</select></label>
          <form onSubmit={(e) => { e.preventDefault(); setAnnual(numText(new FormData(e.currentTarget).get("annual")) ?? "0"); }}>
            <label className="field"><span>Rendimiento anual que supones (%)</span><input name="annual" defaultValue="0" autoComplete="off" /></label>
            <button type="submit" className="ghost">Aplicar</button>
          </form>
        </div>
        <p className="muted small">Con 0% solo ves los altibajos. No pongas lo que ganaste antes como si se fuera a repetir.</p>
      </section>
      {error && <p role="alert" className="error">{error}</p>}
      {!data && !error && <Loading label="Calculando el rango…" rows={[110, 320]} />}
      {data && !data.evaluable && <div className="card empty"><h2>No se puede calcular</h2><p>{data.reason} El historial se descarga en Técnico con «Actualizar acciones de mi cartera».</p></div>}
      {data?.evaluable && <Result d={data} />}
      {data && <Provenance data={data} />}
    </div>
  );
}
