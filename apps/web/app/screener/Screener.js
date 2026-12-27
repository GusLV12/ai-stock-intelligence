"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { api, apiDownloadGet, apiUpload, ApiError, fmtExact, numText as num, pctToDecimal as pct } from "../lib/api";
import Icon from "../lib/Icon";
import { sortRows } from "../lib/Sortable";
import { MotionPanel } from "../lib/Motion";
import ResultGuide from "../lib/ResultGuide";
import Statements from "../lib/Statements";
import SavedFilters, { PERCENTS, UNITS } from "./SavedFilters";
import "./screener.css";

const signed = (v) => (v == null ? null : `${Number(v) > 0 ? "+" : ""}${(Number(v) * 100).toFixed(1)}%`);
const fmtPct = (v) => (v == null ? "—" : `${(Number(v) * 100).toFixed(1)}%`);

const TEMPLATE =
  "ticker,fiscal_year,period_end,published_at,currency,revenue,gross_profit,operating_income,net_income,cfo,capex,ebitda,total_assets,current_assets,current_liabilities,long_term_debt,total_debt,cash,shares_outstanding\n" +
  "AAA,2025,2025-12-31,2026-02-20,USD,1200,400,,100,150,30,,1100,500,300,250,300,80,100\n";

const FILTER_LABELS = {
  min_fscore: "F-Score mínimo",
  min_margin_of_safety: "Margen de seguridad",
  require_positive_fcf: "FCF positivo",
  max_debt_to_assets: "Deuda sobre activos",
  min_revenue_growth: "Crecimiento de ventas",
  require_fresh_data: "Datos vigentes",
  max_pe: "P/E máximo",
  min_roic: "ROIC mínimo",
  max_dilution: "Dilución máxima",
  min_operating_margin: "Margen de operación",
  min_eps_growth: "Crecimiento por acción",
  min_fcf_growth: "Crecimiento del flujo libre",
  min_market_cap: "Valor de mercado",
  min_dollar_volume: "Volumen diario",
  sector: "Sector",
  country: "País",
};

function Rating({ rating, detail }) {
  return <><span className={rating.label === "No evaluable" ? "muted" : undefined} title={rating.basis}>{rating.label}</span>{detail && <small className="src">{detail}</small>}</>;
}

// Los cortes son los de _ratings en modules/fundamentals/screener.py: si cambian allá, cambian aquí.
const RESULT_ITEMS = [
  ["Cobertura", "Cuántas acciones y ADR de tu catálogo tienen estados financieros, y cuáles quedaron sin evaluar."],
  ["F-Score", "Cuántos de los 9 criterios contables de Piotroski cumple. Más alto es mejor."],
  ["Valoración", "Atractiva con un margen de seguridad de 25 % o más, neutral entre 0 y 25 %, y cara si el precio supera tu valor estimado."],
  ["Calidad", "Sale del F-Score: alta desde 7, media de 4 a 6 y baja por debajo de 4. Debajo va el ROIC, lo que gana por cada peso invertido en el negocio."],
  ["Crecimiento", "Ventas del último año: alto si suben más de 10 %, moderado hasta 10 % y negativo si bajan."],
  ["Riesgo", "Alto si la deuda pasa de 60 % de los activos o el activo circulante no cubre el pasivo circulante; medio si la deuda pasa de 40 %."],
  ["Datos", "Buena, parcial o pobre, según lo completos y recientes que sean los estados y el precio."],
  ["Por qué", "El filtro que no cumple o el dato que le falta a cada empresa, con el ejercicio y la fuente que se usaron."],
];

/** Primeras emisoras de una lista; la tabla de abajo las tiene todas. */
const firstFew = (list, max = 6) => (list.length > max ? `${list.slice(0, max).join(", ")} y ${list.length - max} más` : list.join(", "));

function payload(f) {
  const body = {};
  if (num(f.get("min_fscore"))) body.min_fscore = num(f.get("min_fscore")); // como texto: un valor inválido se rechaza, no se ignora
  if (f.get("allow_partial_fscore")) body.allow_partial_fscore = true;
  for (const key of PERCENTS) if (num(f.get(key))) body[key] = pct(num(f.get(key)));
  if (f.get("require_positive_fcf")) body.require_positive_fcf = true;
  if (num(f.get("max_pe"))) body.max_pe = num(f.get("max_pe"));
  for (const [key, unit] of Object.entries(UNITS)) {
    const value = num(f.get(key));
    if (value) body[key] = Number.isFinite(Number(value)) ? String(Number(value) * unit) : value;
  }
  for (const key of ["sector", "country"]) if (f.get(key)) body[key] = f.get(key);
  if (f.get("require_fresh_data")) body.require_fresh_data = true;
  if (num(f.get("as_of"))) body.as_of = num(f.get("as_of"));
  return body;
}

const ORDERS = [
  { key: "ticker", label: "Emisora", text: true, dir: "asc" },
  { key: "fscore", label: "F-Score, mayor primero", value: (r) => r.fscore.score },
  { key: "margin", label: "Margen de seguridad, mayor primero", value: (r) => r.metrics.margin_of_safety },
  { key: "pe", label: "P/E, menor primero", dir: "asc", value: (r) => r.metrics.pe },
  { key: "roic", label: "ROIC, mayor primero", value: (r) => r.metrics.roic },
  { key: "growth", label: "Crecimiento de ventas, mayor primero", value: (r) => r.metrics.revenue_growth },
];

function downloadBlob(blob, name) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  URL.revokeObjectURL(url);
}

export default function Screener() {
  const router = useRouter();
  const [state, setState] = useState({ status: "idle" });
  const [showAll, setShowAll] = useState(false);
  const [order, setOrder] = useState("ticker");
  const [upload, setUpload] = useState({ status: "idle" });
  const filters = useRef(null);
  const results = useRef(null);
  const [options, setOptions] = useState({ sectors: [], countries: [] });
  useEffect(() => {
    let alive = true;
    // Sin la lista, los demás filtros siguen sirviendo.
    api("/api/v1/screeners/fair-value").then((d) => { if (alive) setOptions(d); }).catch(() => {});
    return () => { alive = false; };
  }, []);

  function onAuthError(err) {
    if (err instanceof ApiError && (err.status === 401 || err.status === 403)) {
      router.replace("/login");
      return true;
    }
    return false;
  }

  async function onRun(e) {
    e.preventDefault();
    setState({ status: "loading" });
    results.current?.scrollIntoView({ block: "start" }); // el botón queda lejos de los resultados
    try {
      const data = await api("/api/v1/screeners/fair-value", { method: "POST", body: payload(new FormData(e.currentTarget)) });
      setState({ status: "ready", data });
    } catch (err) {
      if (!onAuthError(err)) setState({ status: "error", message: err.message });
    }
  }

  async function onUpload(e) {
    const file = e.target.files?.[0];
    if (!file) return;
    setUpload({ status: "loading" });
    try {
      const r = await apiUpload("/api/v1/fundamentals/import", file);
      setUpload({ status: "ok", message: `Importado: ${r.created} nuevos, ${r.new_versions} reexpresiones, ${r.unchanged} sin cambio.` });
    } catch (err) {
      if (!onAuthError(err)) setUpload({ status: "error", message: err.message });
    }
    e.target.value = "";
  }

  async function downloadXlsxTemplate() {
    try {
      downloadBlob(await apiDownloadGet("/api/v1/fundamentals/import?format=xlsx"), "plantilla-estados-financieros.xlsx");
    } catch (err) {
      setUpload({ status: "error", message: err.message });
    }
  }

  async function exportResults(format) {
    try {
      downloadBlob(await apiDownloadGet(`/api/v1/screeners/runs/${state.data.id}?format=${format}`), `screener-${state.data.id}.${format}`);
    } catch (err) {
      setState({ status: "error", message: err.message });
    }
  }

  const data = state.status === "ready" ? state.data : null;
  const rows = data ? sortRows(showAll ? data.rows : data.rows.filter((r) => r.passed), { key: order, dir: ORDERS.find((o) => o.key === order).dir ?? "desc" }, ORDERS) : [];

  return (
    <main className="wrap screener-page">
      <header className="top">
        <div>
          <h1>Screener</h1>
          <p className="muted">Lista de empresas para INVESTIGAR. No es una recomendación de compra.</p>
        </div>
        <nav className="actions" aria-label="Principal">
          <Link className="btn ghost" href="/fair-value">Fair Value</Link>
          <Link className="btn ghost" href="/">Portafolio</Link>
        </nav>
      </header>

      <div className="screener-layout">
      <div className="screener-sidebar card">
      <section className="screener-data stack" aria-label="Datos financieros">
        <h2>Datos financieros</h2>
        <p className="muted">Carga estados financieros anuales en CSV o Excel (.xlsx) con las columnas de la plantilla. El XLSX de posiciones de GBM no contiene estos estados. Los de tus emisoras se traen solos de Yahoo (no oficial) una vez al mes; lo que cargues tú no se reemplaza. Los datos faltantes no se convierten en cero.</p>
        <Statements />
        <div className="row-actions">
          <label className="btn screener-upload">
            Subir CSV o Excel
            <input className="screener-file" type="file" accept=".csv,.xlsx,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" onChange={onUpload} />
          </label>
          <button type="button" className="ghost" onClick={() => downloadBlob(new Blob([TEMPLATE], { type: "text/csv" }), "plantilla-estados-financieros.csv")}>
            Plantilla CSV
          </button>
          <button type="button" className="ghost" onClick={downloadXlsxTemplate}>Plantilla Excel</button>
        </div>
        {upload.status === "loading" && <p role="status">Importando…</p>}
        {upload.status === "ok" && <p role="status">{upload.message}</p>}
        {upload.status === "error" && <p role="alert" className="error">{upload.message}</p>}
      </section>

      <form className="screener-filters form" ref={filters} onSubmit={onRun}>
        <SavedFilters formRef={filters} readParams={payload} onAuthError={onAuthError} />
        <fieldset>
          <legend>Filtros (todos opcionales)</legend>
          <label className="field"><span>F-Score mínimo (0–9)</span><input name="min_fscore" placeholder="7" /></label>
          <label className="field"><span>Margen de seguridad mínimo (%)</span><input name="min_margin_of_safety" placeholder="25" />
            <small className="muted">Usa tu última valoración guardada y el precio actual</small></label>
          <label className="field"><span>Deuda sobre activos máxima (%)</span><input name="max_debt_to_assets" placeholder="50" /></label>
          <label className="field"><span>Crecimiento de ventas mínimo (%)</span><input name="min_revenue_growth" placeholder="5" /></label>
          <label className="field"><span>Datos hasta la fecha</span><input type="date" name="as_of" />
            <small className="muted">Solo usa lo que ya era público ese día; vacío, usa hoy</small></label>
        </fieldset>
        <fieldset>
          <legend>Precio, tamaño y negocio</legend>
          <label className="field"><span>P/E máximo</span><input name="max_pe" inputMode="decimal" placeholder="25" /></label>
          <label className="field"><span>ROIC mínimo (%)</span><input name="min_roic" inputMode="decimal" placeholder="15" />
            <small className="muted">Lo que gana por cada peso invertido en el negocio</small></label>
          <label className="field"><span>Margen de operación mínimo (%)</span><input name="min_operating_margin" inputMode="decimal" placeholder="15" /></label>
          <label className="field"><span>Crecimiento de la utilidad por acción mínimo (%)</span><input name="min_eps_growth" placeholder="5" /></label>
          <label className="field"><span>Crecimiento del flujo libre mínimo (%)</span><input name="min_fcf_growth" placeholder="5" />
            <small className="muted">Frente al año anterior; si entonces perdió, no se puede calcular</small></label>
          <label className="field"><span>Dilución anual máxima (%)</span><input name="max_dilution" inputMode="decimal" placeholder="2" />
            <small className="muted">Cuánto creció su número de acciones; 0 pide que no emita</small></label>
          <label className="field"><span>Valor de mercado mínimo (miles de millones USD)</span><input name="min_market_cap" inputMode="decimal" placeholder="10" /></label>
          <label className="field"><span>Volumen diario mínimo (millones USD)</span><input name="min_dollar_volume" inputMode="decimal" placeholder="50" /></label>
          <label className="field"><span>Sector</span><select name="sector"><option value="">Todos</option>{options.sectors.map((s) => <option key={s}>{s}</option>)}</select></label>
          <label className="field"><span>País de la sede</span><select name="country"><option value="">Todos</option>{options.countries.map((s) => <option key={s}>{s}</option>)}</select></label>
        </fieldset>
        <fieldset>
          <legend>Opciones</legend>
          <label className="check"><input type="checkbox" name="require_positive_fcf" /> Exigir flujo de caja libre positivo</label>
          <label className="check"><input type="checkbox" name="require_fresh_data" /> Exigir estados financieros vigentes (≤ 15 meses)</label>
          <label className="check"><input type="checkbox" name="allow_partial_fscore" /> Aceptar F-Score parcial (algún criterio sin dato)</label>
        </fieldset>
        <button type="submit" disabled={state.status === "loading"}>{state.status === "loading" ? "Evaluando…" : "Ejecutar y guardar"}</button>
      </form>
      </div>

      <div className="screener-main" ref={results}>
      {state.status === "error" && <p role="alert" className="error">{state.message}</p>}
      {state.status === "idle" && (
        <ResultGuide title="Resultados del screener" lead="Ejecuta una corrida, con o sin filtros. Así se lee lo que verás:" items={RESULT_ITEMS}
          note="Lo que no se puede calcular dice «No evaluable». No se muestran resultados de ejemplo.">
          <p className="small">Para tener la valoración, guarda antes una en <Link href="/fair-value">Fair Value</Link>.</p>
        </ResultGuide>
      )}
      {state.status === "loading" && <section className="card screener-initial" role="status">Evaluando emisoras y guardando la corrida…</section>}

      {data && (
        <MotionPanel className="stack screener-results" role="region" aria-label="Resultados">
          <h2>Resultados del screener</h2>
          <p className="notice" role="note">
            {data.disclaimer} Corrida #{data.id} guardada ({data.model_version}). {data.consensus.reason}
          </p>
          <div className="stats screener-stats">
            <div className="card stat"><span className="label">Universo (acciones y ADR)</span><strong>{data.coverage.universe}</strong></div>
            <div className="card stat"><span className="label">Con estados financieros</span><strong>{data.coverage.with_financials}</strong></div>
            <div className="card stat"><span className="label">Aprobadas</span><strong>{data.coverage.passed}</strong>
              <span className="sub">{firstFew(data.candidates) || "ninguna"}</span></div>
            <div className="card stat"><span className="label">No aprobadas</span><strong>{data.rows.filter((r) => !r.passed).length}</strong></div>
              <div className="card stat"><span className="label">Sin datos financieros</span>
                <strong>{data.coverage.without_financials.length}</strong><span className="sub">{firstFew(data.coverage.without_financials)}</span></div>
          </div>

          <div className="row-actions screener-results-actions">
            <label className="check"><input type="checkbox" checked={showAll} onChange={(e) => setShowAll(e.target.checked)} /> Mostrar también las no aprobadas</label>
            <label className="screener-order">Ordenar por <select value={order} onChange={(e) => setOrder(e.target.value)}>{ORDERS.map((o) => <option key={o.key} value={o.key}>{o.label}</option>)}</select></label>
            <div className="row-actions"><button type="button" className="ghost" onClick={() => exportResults("csv")}><Icon name="download" /> Exportar CSV</button><button type="button" className="ghost" onClick={() => exportResults("xlsx")}><Icon name="download" /> Exportar Excel</button></div>
          </div>

          {rows.length === 0 ? (
            <div className="card empty"><h2>Sin resultados</h2><p>Ninguna empresa cumple todos los filtros con los datos disponibles.</p></div>
          ) : (
            <div className="tablewrap">
              <table>
                <caption className="sr">Resultados del screener</caption>
                <thead>
                  <tr>
                    <th scope="col">Emisora</th><th scope="col">Estado</th><th scope="col" className="num">F-Score</th>
                    <th scope="col" className="num">Margen</th><th scope="col" className="num">FCF</th>
                    <th scope="col">Valoración</th><th scope="col">Calidad</th><th scope="col">Crecim.</th>
                    <th scope="col">Riesgo</th><th scope="col">Datos</th><th scope="col">Por qué</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((r) => (
                    <tr key={r.ticker}>
                      <th scope="row"><Link href={`/accion/${encodeURIComponent(r.ticker)}`}>{r.ticker}</Link></th>
                      <td><span className={`screener-status ${r.passed ? "is-passed" : "is-failed"}`}>{r.passed ? "Aprobada" : "No aprobada"}</span></td>
                      <td className="num">{r.fscore.score ?? "—"}{r.fscore.status === "parcial" ? ` /${r.fscore.evaluable_criteria}` : ""}</td>
                      <td className="num">{fmtPct(r.metrics.margin_of_safety)}</td>
                      <td className="num">{fmtExact(r.metrics.free_cash_flow, r.data_refs.currency)}</td>
                      <td><Rating rating={r.ratings.valuation} detail={r.metrics.pe != null ? `P/E ${Number(r.metrics.pe).toFixed(1)}` : r.metrics.loss && "pierde"} /></td>
                      <td><Rating rating={r.ratings.financial_quality} detail={r.metrics.roic != null && `ROIC ${fmtPct(r.metrics.roic)}`} /></td>
                      <td><Rating rating={r.ratings.growth} detail={signed(r.metrics.revenue_growth)} /></td>
                      <td><Rating rating={r.ratings.risk} /></td>
                      <td><Rating rating={r.ratings.data_quality} /></td>
                      <td>
                        {r.failed_filters.length > 0 && <div>Falla: {r.failed_filters.map((f) => FILTER_LABELS[f] ?? f).join(", ")}</div>}
                        {r.missing_data_filters.length > 0 && <div className="muted">Sin dato: {r.missing_data_filters.map((f) => FILTER_LABELS[f] ?? f).join(", ")}</div>}
                        {r.passed && <span className="muted">FY{r.data_refs.fiscal_year} v{r.data_refs.version} · {r.data_refs.source === "SEC_EDGAR" ? "SEC" : r.data_refs.source}</span>}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </MotionPanel>
      )}
      </div>
      </div>
    </main>
  );
}
