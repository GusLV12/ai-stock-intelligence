"use client";

import { useState } from "react";
import { apiUpload, fmtDay, plural } from "../lib/api";
import Icon from "../lib/Icon";

const pct = (v) => `${(Number(v) * 100).toFixed(2)}%`;
const part = (v) => (Number(v) > 0 ? pct(v) : "—");

/** Qué empresas hay dentro de los fondos y cuánto se repite con lo que se tiene directamente. */
export default function FundComposition({ data, guard, onSaved }) {
  const [state, setState] = useState({ status: "idle" });
  if (!data?.funds?.length) return null;

  async function onSubmit(e) {
    e.preventDefault();
    const form = e.currentTarget;
    const f = new FormData(form);
    const file = f.get("file");
    if (!file?.size) return setState({ status: "error", message: "Elige el archivo de composición." });
    setState({ status: "loading" });
    try {
      const r = await apiUpload("/api/v1/portfolio/fund-compositions", file, { ticker: f.get("ticker"), as_of: f.get("as_of") });
      setState({ status: "ok", message: r.created ? `Composición guardada: ${plural(r.companies, "empresa", "empresas")}.` : "Ese archivo ya estaba cargado." });
      form.reset();
      onSaved();
    } catch (err) {
      if (!guard(err)) setState({ status: "error", message: err.message });
    }
  }

  const loaded = data.funds.filter((f) => f.loaded);
  const missing = data.funds.filter((f) => !f.loaded).map((f) => f.ticker);
  const stale = loaded.filter((f) => f.stale).map((f) => f.ticker);
  return (
    <section className="card stack intel-funds" aria-labelledby="intel-funds-title">
      <div>
        <h3 id="intel-funds-title">Dentro de tus fondos</h3>
        <p className="muted small">Suma lo que tienes de cada empresa directamente y dentro de tus fondos. Pesos sobre el valor total de la cartera.</p>
      </div>
      {data.note && <p className="notice" role="note">{loaded.length > 0 && missing.length > 0 ? `Falta la composición de ${missing.join(", ")}: lo que ${missing.length > 1 ? "contienen" : "contiene"} no está sumado aquí.` : data.note}</p>}
      {stale.length > 0 && <p className="notice warn" role="status">Los datos de {stale.join(", ")} tienen más de 120 días. Carga unos más recientes.</p>}
      {loaded.length > 0 && <ul className="small">{loaded.map((f) => (
        <li key={f.instrument_id}><strong>{f.ticker}</strong>: {plural(f.companies, "empresa", "empresas")}, {pct(f.identified)} del fondo identificado. Datos del {fmtDay(f.as_of)}.</li>
      ))}</ul>}
      {data.available && <>
        <p>{data.overlap.length ? `Tienes ${plural(data.overlap.length, "empresa", "empresas")} por partida doble (${data.overlap.slice(0, 8).join(", ")}${data.overlap.length > 8 ? "…" : ""}): tus fondos añaden ${pct(data.overlap_weight)} a esas posiciones.` : "Ninguna empresa que tengas directamente aparece en tus fondos."}</p>
        <div className="data-table"><div className="tablewrap intel-issuer-table" tabIndex={0} role="region" aria-label="Empresas directas y dentro de fondos, con desplazamiento">
          <table>
            <caption className="sr">Empresas directas y dentro de fondos</caption>
            <thead><tr><th scope="col">Empresa</th><th scope="col" className="num col-wide">Directo</th><th scope="col" className="num col-wide">En fondos</th><th scope="col" className="num">Total</th></tr></thead>
            <tbody>{data.companies.map((c) => (
              <tr key={c.ticker}><th scope="row">{c.ticker}{c.name && <small className="src">{c.name}</small>}</th><td className="num col-wide">{part(c.direct)}</td><td className="num col-wide">{part(c.indirect)}</td><td className="num">{pct(c.total)}
                {Number(c.direct) > 0 && <small className="src col-narrow">{pct(c.direct)} directo</small>}
                {Number(c.indirect) > 0 && <small className="src col-narrow">{pct(c.indirect)} en fondos</small>}</td></tr>
            ))}</tbody>
          </table>
        </div></div>
        <p className="muted small">{data.company_count > data.companies.length ? `Las ${data.companies.length} mayores de ${data.company_count}. ` : ""}{Number(data.unidentified) > 0 ? `${pct(data.unidentified)} de la cartera está en fondos sin empresa identificada. ` : ""}Los símbolos se comparan tal cual: dos series de una misma empresa, como GOOG y GOOGL, salen por separado.</p>
      </>}
      <details>
        <summary>Cargar la composición de un fondo</summary>
        <form className="form" onSubmit={onSubmit}>
          <fieldset>
            <legend className="sr">Archivo de composición</legend>
            <label className="field"><span>Fondo</span><select name="ticker">{data.funds.map((f) => <option key={f.instrument_id}>{f.ticker}</option>)}</select></label>
            <label className="field"><span>Fecha de los datos</span><input type="date" name="as_of" required /></label>
            <label className="field"><span>Archivo (CSV o Excel)</span><input type="file" name="file" accept=".csv,.xlsx" required />
              <small className="muted">Descárgalo de la página de la emisora del fondo. Debe traer símbolo y peso.</small></label>
          </fieldset>
          <button type="submit" disabled={state.status === "loading"}><Icon name="upload" /> {state.status === "loading" ? "Leyendo…" : "Cargar composición"}</button>
        </form>
      </details>
      {(state.status === "ok" || state.status === "error") && <p role={state.status === "error" ? "alert" : "status"} className={state.status === "error" ? "error" : undefined}>{state.message}</p>}
    </section>
  );
}
