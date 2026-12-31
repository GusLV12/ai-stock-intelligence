"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { api, ApiError, fmtAmount, fmtDay, fmtExact, fmtMoney, numText as num, pctToDecimal as pct, plural, providerLabel } from "../lib/api";
import { MotionPanel } from "../lib/Motion";
import "./fair-value.css";

const list = (v) => String(v ?? "").split(/[,\s]+/).filter(Boolean).map((x) => x.replace(",", "."));

const EXAMPLE = {
  instrument_class: "STOCK", sector_kind: "non_financial", market_price: "80", currency: "USD",
  financials_as_of: "2025-12-31", label: "Ejemplo ficticio",
  fcff_base: "100", growth: "0", years: "5", wacc: "10", terminal_growth: "0", net_debt: "0", diluted_shares: "10",
  bear_wacc: "12", bull_growth: "4", ddm_d1: "", ddm_r: "", ddm_g: "",
  rel_method: "pe", rel_metric: "8", rel_multiples: "10, 12, 14",
};

const TERMS = { fcff_base: "Flujo de caja libre", net_debt: "Deuda neta", diluted_shares: "Acciones", eps: "Utilidad por acción", book_value: "Valor en libros por acción", dividend_12m: "Dividendos por acción, 12 meses" };
const BANK_TERMS = ["eps", "book_value", "dividend_12m"]; // en un banco el flujo libre y la deuda neta no sirven
const MIN_PEERS = 3;

/** Datos de los estados para copiar al formulario. El crecimiento y las tasas son supuestos del usuario: solo se le da el
 * crecimiento pasado como referencia. */
function Inputs({ data, onUse }) {
  if (!data) return null;
  if (data.reason) return <p className="muted small">{data.reason}</p>;
  const grew = [["Ingresos", data.revenue_growth], ["Flujo libre", data.fcf_growth]].filter(([, g]) => g);
  return <div className="fv-inputs-card">
    <dl>{Object.entries(TERMS).filter(([key]) => !data.bank || BANK_TERMS.includes(key)).map(([key, label]) => <div key={key}><dt>{label}</dt><dd>{data[key] == null ? "—" : fmtExact(data[key], key === "diluted_shares" ? undefined : data.currency)}</dd></div>)}</dl>
    <p className="muted small">Ejercicio {data.fiscal_year}, cerrado el {fmtDay(data.period_end)}; fuente: {providerLabel(data.source)}. {data.notes.join(" ")}</p>
    {grew.length > 0 && <p className="muted small">Crecimiento pasado por año: {grew.map(([label, g]) => `${label.toLowerCase()} ${g.pct}% (${g.from}–${g.to})`).join("; ")}. No significa que vaya a repetirse.</p>}
    {data.roe?.length > 0 && <p className="muted small">Retorno sobre su capital (ROE): {data.roe.map((y) => `${y.pct}% en ${y.year}`).join(", ")}. Tampoco es un pronóstico.</p>}
    <button type="button" onClick={onUse}>Usar estos datos</button>
  </div>;
}

function Field({ label, name, defaults, hint, type = "text" }) {
  return (
    <label className="field">
      <span>{label}</span>
      <input type={type} name={name} defaultValue={defaults[name] ?? ""} autoComplete="off" />
      {hint && <small className="muted">{hint}</small>}
    </label>
  );
}

function buildPayload(f) {
  const body = {
    instrument_class: f.get("instrument_class"), sector_kind: f.get("sector_kind"),
    market_price: num(f.get("market_price")), currency: f.get("currency") || undefined,
    financials_as_of: f.get("financials_as_of") || undefined, label: f.get("label") || undefined,
  };
  if (num(f.get("fcff_base"))) {
    const dcf = {
      fcff_base: num(f.get("fcff_base")), growth: pct(num(f.get("growth"))), years: num(f.get("years")),
      wacc: pct(num(f.get("wacc"))), terminal_growth: pct(num(f.get("terminal_growth"))),
      net_debt: num(f.get("net_debt")) ?? "", diluted_shares: num(f.get("diluted_shares")),
    };
    const scenarios = {};
    if (num(f.get("bear_wacc"))) scenarios.bear = { wacc: pct(num(f.get("bear_wacc"))) };
    if (num(f.get("bull_growth"))) scenarios.bull = { growth: pct(num(f.get("bull_growth"))) };
    if (Object.keys(scenarios).length) dcf.scenarios = scenarios;
    body.dcf = dcf;
  }
  if (num(f.get("ddm_d1"))) {
    const d1 = num(f.get("ddm_d1")), cost_of_equity = pct(num(f.get("ddm_r"))), stable = pct(num(f.get("ddm_g")));
    const high = num(f.get("ddm_high")), years = num(f.get("ddm_years"));
    if (Boolean(high) !== Boolean(years)) throw new Error("Para dos etapas de dividendos indica el crecimiento inicial y sus años, o deja los dos vacíos.");
    body.ddm = high ? { mode: "two_stage", d1, g_high: pct(high), years_high: years, g_stable: stable, cost_of_equity }
      : { mode: "gordon", d1, cost_of_equity, growth: stable };
  }
  if (num(f.get("rel_metric"))) {
    const relative = { method: f.get("rel_method"), metric: num(f.get("rel_metric")), multiples: list(f.get("rel_multiples")) };
    if (relative.method === "ev_ebitda") {
      relative.net_debt = num(f.get("net_debt")); relative.diluted_shares = num(f.get("diluted_shares"));
      if (!relative.net_debt || !relative.diluted_shares) throw new Error("EV/EBITDA necesita la deuda neta y las acciones: escríbelas en el paso DCF.");
    }
    body.relative = [relative];
  }
  if (num(f.get("res_book"))) {
    body.residual = {
      book_value: num(f.get("res_book")), roe: pct(num(f.get("res_roe"))), cost_of_equity: pct(num(f.get("res_r"))),
      payout: pct(num(f.get("res_payout"))), years: num(f.get("res_years")), persistence: pct(num(f.get("res_keep")) || "0"),
    };
  }
  return body;
}

const MULTIPLES = { pe: "P/E", p_fcf: "P/FCF", p_s: "P/S", p_b: "P/B", ev_ebitda: "EV/EBITDA" };
const METHODS = { dcf: "Flujo de caja descontado (DCF)", ddm: "Dividendos descontados (DDM)", residual: "Retorno sobre capital" };
const methodName = (method) => METHODS[method] ?? (method.startsWith("relative:") ? `Múltiplo ${MULTIPLES[method.slice(9)] ?? method.slice(9)}` : method);
/** Las advertencias llegan como «dcf: texto»; aquí se cambia la clave por el nombre del método. */
const warning = (text) => text.replace(/^(dcf|ddm|residual|relative:\w+): /, (_, method) => `${methodName(method)}: `);
const fmtPct = (v) => (v == null ? "—" : `${(Number(v) * 100).toFixed(1)}%`);

function Sensitivity({ caption, corner, rows, columns, values, format }) {
  return (
    <div className="tablewrap">
      <table>
        <caption className="sr">{caption}</caption>
        <thead>
          <tr><th scope="col">{corner}</th>{columns.map((c) => (<th key={c} scope="col" className="num">{fmtPct(c)}</th>))}</tr>
        </thead>
        <tbody>
          {rows.map((row, i) => (
            <tr key={row}>
              <th scope="row">{fmtPct(row)}</th>
              {values[i].map((v, j) => (<td key={j} className="num">{format(v)}</td>))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Result({ r, saved }) {
  const value = (v) => fmtAmount(v, r.currency);
  const dcf = r.methods.find((m) => m.method === "dcf" && m.applicable);
  const residual = r.methods.find((m) => m.method === "residual" && m.applicable);
  return (
    <section className="stack" aria-label="Resultado">
      <p className="notice" role="note">Depende de tus supuestos: con otros, el valor cambia. {saved ? `Guardada como valoración #${r.id}` : "Cálculo sin guardar"} (versión {r.assumptions_version ?? r.model_version}).</p>
      {!r.evaluable && <p className="notice warn" role="alert">No evaluable con estos supuestos y este tipo de instrumento.</p>}

      <div className="stats">
        <div className="card stat"><span className="label">Precio de mercado</span><strong>{value(r.market_price)} {r.currency}</strong></div>
        <div className="card stat">
          <span className="label">Valor central</span>
          <strong>{r.central_value != null ? value(r.central_value) : "Sin valor central"}</strong>
          {!r.compatible && r.evaluable && <span className="sub">Los métodos no son compatibles entre sí</span>}
        </div>
        <div className="card stat">
          <span className="label">Margen de seguridad</span>
          <strong>{fmtPct(r.margin_of_safety_base)}</strong>
          <span className="sub">Potencial hasta el valor: {fmtPct(r.upside_to_value)}</span>
        </div>
        {r.valuation_range && (
          <div className="card stat"><span className="label">Rango entre métodos</span><strong>{value(r.valuation_range.low)} – {value(r.valuation_range.high)}</strong></div>
        )}
        {r.scenario_range && (
          <div className="card stat">
            <span className="label">Escenarios DCF</span>
            <strong>{value(r.scenario_range.bear)} · {value(r.scenario_range.base)} · {value(r.scenario_range.bull)}</strong>
            <span className="sub">pesimista · base · optimista</span>
          </div>
        )}
        {r.reverse_dcf?.solved && (
          <div className="card stat">
            <span className="label">Crecimiento implícito en el precio</span>
            <strong>{fmtPct(r.reverse_dcf.implied_growth)} anual</strong>
            <span className="sub">DCF inverso del FCFF</span>
          </div>
        )}
        {residual && (
          <div className="card stat">
            <span className="label">ROE implícito en el precio</span>
            <strong>{residual.implied.solved ? `${fmtPct(residual.implied.implied_roe)} anual` : "—"}</strong>
            <span className="sub">{residual.implied.solved ? "El que justificaría el precio con tus demás supuestos" : residual.implied.reason}</span>
          </div>
        )}
      </div>

      <div className="tablewrap">
        <table>
          <caption className="sr">Métodos</caption>
          <thead><tr><th scope="col">Método</th><th scope="col" className="num">Valor por acción</th><th scope="col">Estado</th></tr></thead>
          <tbody>
            {r.methods.map((m) => (
              <tr key={m.method}>
                <th scope="row">{methodName(m.method)}</th>
                <td className="num">{m.applicable ? value(m.value_per_share) : "—"}</td>
                <td>{m.applicable ? "Aplica" : <span className="muted">{m.reason}</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {dcf?.sensitivity && <Sensitivity caption="Sensibilidad WACC por crecimiento terminal" corner="WACC \ g" rows={dcf.sensitivity.wacc} columns={dcf.sensitivity.terminal_growth} values={dcf.sensitivity.value_per_share} format={value} />}
      {residual && <Sensitivity caption="Sensibilidad del costo de capital por ROE" corner="Costo \ ROE" rows={residual.sensitivity.cost_of_equity} columns={residual.sensitivity.roe} values={residual.sensitivity.value_per_share} format={value} />}

      {r.warnings.length > 0 && (
        <div className="card">
          <h2>Advertencias</h2>
          <ul className="pending-list">{r.warnings.map((w) => (<li key={w}>{warning(w)}</li>))}</ul>
        </div>
      )}
    </section>
  );
}

export default function FairValueLab({ multiples }) {
  const router = useRouter();
  const [defaults, setDefaults] = useState({});
  const [formKey, setFormKey] = useState(0);
  const [state, setState] = useState({ status: "idle" });
  const [mode, setMode] = useState("guided");
  const [step, setStep] = useState(0);
  const [instruments, setInstruments] = useState([]);
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState(null);
  const [local, setLocal] = useState(null);
  const [history, setHistory] = useState([]);
  const [notice, setNotice] = useState("");
  const [priceMode, setPriceMode] = useState("manual");
  const [lastPayload, setLastPayload] = useState(null);
  const requestId = useRef(0);
  const form = useRef(null);
  const [copied, setCopied] = useState("");

  async function loadHistory() {
    try { setHistory(await api("/api/v1/valuations/fair-value")); }
    catch (err) { setNotice(`No se pudo cargar el historial: ${err.message}`); }
  }
  useEffect(() => {
    let live = true;
    api("/api/v1/instruments").then((data) => { if (live) setInstruments(Array.isArray(data) ? data : data.results ?? []); })
      .catch((err) => { if (live) setNotice(`No se pudieron cargar las emisoras: ${err.message}`); });
    api("/api/v1/valuations/fair-value").then((data) => { if (live) setHistory(data); })
      .catch((err) => { if (live) setNotice(`No se pudo cargar el historial: ${err.message}`); });
    return () => { live = false; };
  }, []);

  async function chooseInstrument(instrument) {
    const id = ++requestId.current;
    setSelected(instrument); setQuery(""); setCopied(""); setLocal({ loading: true }); setState({ status: "idle" });
    const [priceResult, financialResult, inputsResult] = await Promise.allSettled([
      api(`/api/v1/market/prices?instrument=${instrument.id}`), api(`/api/v1/fundamentals/${instrument.id}`),
      api(`/api/v1/fundamentals/${instrument.id}/fair-value-inputs`),
    ]);
    if (id !== requestId.current) return;
    const price = priceResult.status === "fulfilled" ? priceResult.value : null;
    const financials = financialResult.status === "fulfilled" ? financialResult.value : null;
    setLocal({ price, financials, inputs: inputsResult.status === "fulfilled" ? inputsResult.value : null, priceError: priceResult.status === "rejected" && priceResult.reason.status !== 404 ? priceResult.reason.message : "", financialError: financialResult.status === "rejected" ? financialResult.reason.message : "" });
    setPriceMode(price ? "registered" : "manual");
    setDefaults({ instrument_class: instrument.asset_class, sector_kind: instrument.sector_kind || "non_financial", currency: price?.currency || instrument.currency, market_price: price?.price || "", label: instrument.name });
    setFormKey((k) => k + 1);
  }

  /** Métrica de la emisora y múltiplos de sus comparables para el método elegido; vacío si no hay al menos tres. */
  function fillMultiple(method) {
    const { inputs } = local, fields = form.current.elements;
    const peers = (inputs.peers ?? []).filter((p) => p[method] != null), metric = inputs.metrics?.[method];
    const enough = metric != null && peers.length >= MIN_PEERS;
    fields.rel_metric.value = enough ? metric : "";
    fields.rel_multiples.value = enough ? peers.map((p) => p[method]).join(", ") : "";
    return enough ? `En Múltiplos quedó el ${MULTIPLES[method]} de ${peers.map((p) => p.ticker).join(", ")}; quita los que no se le parezcan.`
      : `No hay tres comparables con ${MULTIPLES[method]}, así que Múltiplos quedó vacío.`;
  }

  /** Copia los datos al formulario sin tocar los supuestos que ya se hayan escrito. */
  function copyInputs() {
    const { inputs } = local, fields = form.current.elements;
    const values = {
      fcff_base: inputs.fcff_base, net_debt: inputs.net_debt, diluted_shares: inputs.diluted_shares, financials_as_of: inputs.period_end,
      rel_method: inputs.bank ? "p_b" : "pe", res_book: inputs.bank ? inputs.book_value : fields.res_book.value,
    };
    for (const [name, value] of Object.entries(values)) fields[name].value = value ?? "";
    const multiple = fillMultiple(values.rel_method);
    setLastPayload(null); setState({ status: "idle" });
    const main = inputs.bank && inputs.book_value ? "Listo: en Capital faltan tus supuestos (ROE, costo de capital, reparto y años)."
      : inputs.fcff_base ? "Listo: en el DCF faltan tus supuestos (crecimiento, años, WACC y crecimiento terminal)." : "Para esta emisora no se llenó el DCF.";
    setCopied(`${main} ${multiple}`);
    if (inputs.bank && inputs.book_value) setStep(4);
    else if (inputs.fcff_base) setStep(1);
  }

  async function onSubmit(e) {
    e.preventDefault();
    setState({ status: "loading" });
    try {
      const body = buildPayload(new FormData(e.currentTarget));
      if (!body.currency || !/^[A-Za-z]{3}$/.test(body.currency)) throw new Error("Indica una moneda de tres letras, por ejemplo USD.");
      if (selected) body.instrument = selected.id;
      if (selected && priceMode === "registered" && local?.price) {
        delete body.market_price;
        body.expected_price_observed_at = local.price.observed_at;
        body.expected_market_price = local.price.price;
        body.expected_price_provider = local.price.provider;
      }
      const data = await api("/api/v1/valuations/fair-value/preview", { method: "POST", body });
      setLastPayload(body); setState({ status: "ready", data, saved: false }); setStep(5);
    } catch (err) {
      if (err instanceof ApiError && (err.status === 401 || err.status === 403)) {
        router.replace("/login");
        return;
      }
      setState({ status: "error", message: err.message });
    }
  }

  async function save() {
    if (!lastPayload || state.status !== "ready" || state.saved) return;
    setState((s) => ({ ...s, saving: true }));
    try {
      const data = await api("/api/v1/valuations/fair-value", { method: "POST", body: lastPayload });
      setState({ status: "ready", data, saved: true }); await loadHistory();
    } catch (err) { setState({ status: "error", message: err.message }); }
  }

  async function openHistory(id) {
    try {
      const detail = await api(`/api/v1/valuations/${id}`);
      setLastPayload(null); setState({ status: "ready", data: { ...detail.result, id: detail.id }, saved: true, detail }); setStep(5);
    } catch (err) { setNotice(`No se pudo abrir la valoración: ${err.message}`); }
  }
  const matches = query.trim() ? instruments.filter((i) => `${i.name} ${(i.identifiers ?? []).map((x) => x.value).join(" ")}`.toLowerCase().includes(query.trim().toLowerCase())).slice(0, 12) : [];

  return (
    <main className="wrap">
      <header className="top">
        <div>
          <h1>Fair Value Lab</h1>
          <p className="muted">El valor estimado depende de tus supuestos; no es un precio verdadero ni una predicción.</p>
        </div>
        <nav className="actions" aria-label="Principal">
          <button className="ghost" type="button" disabled={state.status === "loading" || state.saving} onClick={() => { requestId.current++; setSelected(null); setCopied(""); setLocal(null); setPriceMode("manual"); setState({ status: "idle" }); setDefaults(EXAMPLE); setFormKey((k) => k + 1); }}>Cargar ejemplo ficticio</button>
          <Link className="btn ghost" href="/">Portafolio</Link>
        </nav>
      </header>

      {notice && <p role="alert" className="notice warn">{notice}</p>}
      {defaults.label === "Ejemplo ficticio" && !selected && <p className="notice" role="note">Datos de ejemplo: no corresponden a una valoración real.</p>}
      <div className="segmented" role="group" aria-label="Modo de trabajo">
        <button type="button" aria-pressed={mode === "guided"} onClick={() => setMode("guided")}>Modo guiado</button>
        <button type="button" aria-pressed={mode === "advanced"} onClick={() => setMode("advanced")}>Modo avanzado</button>
      </div>
      {multiples}
      <section className="fv-search card" aria-labelledby="fv-search-title">
        <div><h2 id="fv-search-title">1. Buscar y cargar una acción</h2><p className="muted">Busca por símbolo o nombre entre las emisoras registradas; también puedes capturar los datos manualmente.</p>
          <label className="field"><span>Buscar acción por símbolo o nombre</span><input type="search" disabled={state.status === "loading" || state.saving} value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Ej. AAPL" /></label>
          {query.trim() && <ul className="fv-matches">{matches.map((i) => <li key={i.id}><span><strong>{i.identifiers?.find((x) => x.kind === "TICKER")?.value || "Sin símbolo"}</strong> · {i.name} · {i.market || "Mercado no indicado"} · {i.currency}</span><button type="button" className="ghost" disabled={state.status === "loading" || state.saving} onClick={() => chooseInstrument(i)}>Cargar acción</button></li>)}{!matches.length && <li>Sin resultados locales.</li>}</ul>}
        </div>
        <aside className="fv-source"><h3>Acción seleccionada</h3>
          {!selected ? <p className="muted">Ninguna. Puedes usar captura manual.</p> : <><strong>{selected.name}</strong><p className="muted">{selected.market || "Mercado no indicado"} · {selected.currency}</p>
            {local?.loading ? <p role="status">Consultando datos locales…</p> : <><p>Precio: {local?.price ? `${local.price.price} ${local.price.currency}` : "No disponible"}</p>
              {local?.price && <p className="muted small">Fuente: {providerLabel(local.price.provider)} · {new Date(local.price.observed_at).toLocaleString("es-MX")} · {local.price.age_hours} h</p>}
              <p>Estados financieros: {local?.financials?.length ? plural(local.financials.length, "registro", "registros") : "No disponibles"}</p>
              {local?.financials?.slice(0, 3).map((f) => <p className="muted small" key={`${f.fiscal_year}-${f.version}`}>Ejercicio {f.fiscal_year}, versión {f.version} · {f.currency} · {providerLabel(f.source)} · cierre {f.period_end} · publicado {f.published_at || "sin fecha"}</p>)}
              {local?.financials?.[0] && <details><summary>Consultar datos del último estado</summary><p className="muted small">Fuente: {providerLabel(local.financials[0].source)} · {local.financials[0].currency}. Es lo publicado, sin convertir.</p><dl>{[["Ingresos", "revenue"], ["Flujo operativo", "cfo"], ["Inversión de capital", "capex"], ["Flujo libre (CFO − CAPEX)", "free_cash_flow"], ["Deuda total", "total_debt"], ["Efectivo", "cash"], ["Acciones", "shares_outstanding"]].map(([label, key]) => <div key={key}><dt>{label}</dt><dd>{local.financials[0][key] ?? "No disponible"}</dd></div>)}</dl>{local.financials[0].currency !== selected.currency && <p className="notice warn">La moneda del estado financiero difiere de la del instrumento; verifica los datos antes de usarlos.</p>}</details>}
              <Inputs data={local?.financials?.length ? local.inputs : null} onUse={copyInputs} />
              {(local?.priceError || local?.financialError) && <p role="alert" className="notice warn">No se pudieron consultar todos los datos: {local.priceError || local.financialError}</p>}
            </>}</>}
        </aside>
      </section>
      {mode === "guided" && <nav className="segmented" aria-label="Pasos de valoración">{["Instrumento", "DCF", "DDM", "Múltiplos", "Capital", "Resultados"].map((name, i) => <button key={name} type="button" aria-current={step === i ? "step" : undefined} onClick={() => setStep(i)}>{i + 1}. {name}</button>)}</nav>}
      {copied && <p className="notice" role="status">{copied}</p>}
      <form key={formKey} ref={form} className="card form" onSubmit={onSubmit} onChange={(e) => { if (e.target.name === "market_price") setPriceMode("manual"); setLastPayload(null); setState({ status: "idle" }); }}>
        <fieldset className="fv-controls" disabled={state.status === "loading" || state.saving}>
        <fieldset hidden={mode === "guided" && step !== 0}>
          <legend>Instrumento</legend>
          <label className="field"><span>Tipo</span>
            <select name="instrument_class" defaultValue={defaults.instrument_class ?? "STOCK"}>
              <option value="STOCK">Acción</option><option value="ADR">ADR</option><option value="ETF">ETF</option><option value="CRYPTO">Cripto</option>
            </select>
          </label>
          <label className="field"><span>Sector</span>
            <select name="sector_kind" defaultValue={defaults.sector_kind ?? "non_financial"}>
              <option value="non_financial">No financiero</option><option value="bank">Banco / financiero</option>
            </select>
          </label>
          <Field label={priceMode === "registered" ? "Precio registrado (editar para captura manual)" : "Precio de mercado manual"} name="market_price" defaults={defaults} />
          {selected && local?.price && <label className="field"><span>Procedencia del precio</span><select value={priceMode} onChange={(e) => { setPriceMode(e.target.value); if (e.target.value === "registered") e.target.form.elements.market_price.value = local.price.price; }}><option value="registered">Último precio registrado</option><option value="manual">Captura manual</option></select></label>}
          <Field label="Moneda" name="currency" defaults={defaults} />
          <Field label="Fecha de estados financieros" type="date" name="financials_as_of" defaults={defaults} />
          <Field label="Etiqueta (opcional)" name="label" defaults={defaults} />
        </fieldset>

        <fieldset hidden={mode === "guided" && step !== 1}>
          <legend>DCF (flujo de caja libre a la firma)</legend>
          <Field label="FCFF del último año" name="fcff_base" defaults={defaults} />
          <Field label="Crecimiento anual (%)" name="growth" defaults={defaults} />
          <Field label="Años proyectados" name="years" defaults={defaults} />
          <Field label="WACC (%)" name="wacc" defaults={defaults} />
          <Field label="Crecimiento terminal (%)" name="terminal_growth" defaults={defaults} />
          <Field label="Deuda neta" name="net_debt" defaults={defaults} />
          <Field label="Acciones diluidas" name="diluted_shares" defaults={defaults} />
          <Field label="Escenario pesimista: WACC (%)" name="bear_wacc" defaults={defaults} />
          <Field label="Escenario optimista: crecimiento (%)" name="bull_growth" defaults={defaults} />
        </fieldset>

        <fieldset hidden={mode === "guided" && step !== 2}>
          <legend>DDM: dividendos descontados (opcional)</legend>
          <Field label="Dividendo esperado D1" name="ddm_d1" defaults={defaults} />
          <Field label="Costo de capital (%)" name="ddm_r" defaults={defaults} />
          <Field label="Crecimiento del dividendo (%)" name="ddm_g" defaults={defaults} hint="El que mantendría a largo plazo" />
          <Field label="Crecimiento inicial (%)" name="ddm_high" defaults={defaults} hint="Opcional: si al principio crecería a otro ritmo" />
          <Field label="Años con ese crecimiento inicial" name="ddm_years" defaults={defaults} />
        </fieldset>

        <fieldset hidden={mode === "guided" && step !== 3}>
          <legend>Múltiplos (opcional)</legend>
          <label className="field"><span>Método</span>
            <select name="rel_method" defaultValue={defaults.rel_method ?? "pe"} onChange={(e) => { if (copied) setCopied(fillMultiple(e.target.value)); }}>
              <option value="pe">P/E</option><option value="p_fcf">P/FCF</option><option value="p_s">P/S</option><option value="p_b">P/B</option><option value="ev_ebitda">EV/EBITDA</option>
            </select>
          </label>
          <Field label="Métrica por acción (EPS, FCF, ventas o valor en libros)" name="rel_metric" defaults={defaults} hint="En EV/EBITDA va el EBITDA total; usa la deuda neta y las acciones del paso DCF" />
          <Field label="Múltiplos de comparables" name="rel_multiples" defaults={defaults} hint="Separados por coma" />
        </fieldset>

        <fieldset hidden={mode === "guided" && step !== 4}>
          <legend>Retorno sobre capital (para bancos, opcional)</legend>
          <Field label="Valor en libros por acción" name="res_book" defaults={defaults} />
          <Field label="ROE esperado (%)" name="res_roe" defaults={defaults} hint="Utilidad anual entre su capital" />
          <Field label="Costo de capital propio (%)" name="res_r" defaults={defaults} hint="Lo que exigirías ganar por el riesgo" />
          <Field label="Utilidad que reparte (%)" name="res_payout" defaults={defaults} hint="0 si no paga dividendos ni recompra" />
          <Field label="Años con ese ROE" name="res_years" defaults={defaults} />
          <Field label="Exceso que conserva después (% por año)" name="res_keep" defaults={defaults} hint="Vacío: después de esos años solo gana su costo de capital" />
        </fieldset>

        <div className="actions"><button type="submit" disabled={state.status === "loading" || local?.loading}>{state.status === "loading" ? "Calculando…" : "Calcular sin guardar"}</button>
          <button type="button" className="ghost" onClick={save} disabled={state.status !== "ready" || state.saved || state.saving || !lastPayload}>{state.saving ? "Guardando…" : "Guardar valoración"}</button></div>
        </fieldset>
      </form>

      {state.status === "error" && <p role="alert" className="error">{state.message}</p>}
      {state.status === "ready" && <MotionPanel><Result r={state.data} saved={state.saved} />{state.detail && <details><summary>Supuestos guardados</summary><pre className="fv-inputs">{JSON.stringify(state.detail.inputs, null, 2)}</pre></details>}</MotionPanel>}
      <section className="card fv-history"><h2>Historial de valoraciones</h2>{history.length ? <ul>{history.map((v) => <li key={v.id}><span>{v.label || `Valoración #${v.id}`} · {new Date(v.created_at).toLocaleString("es-MX")} · {v.model_version} · {v.central_value == null ? "Sin valor central" : fmtMoney(v.central_value, v.currency)}</span><button className="ghost" type="button" disabled={state.status === "loading" || state.saving} onClick={() => openHistory(v.id)}>Ver detalle</button></li>)}</ul> : <p className="muted">Aún no hay valoraciones guardadas.</p>}</section>
    </main>
  );
}
