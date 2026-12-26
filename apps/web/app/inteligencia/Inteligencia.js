"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, fmtAmount, fmtDate, fmtDay, fmtMoney, numText as num, plural, providerLabel } from "../lib/api";
import { MotionPanel } from "../lib/Motion";
import "./inteligencia.css";
import Loading from "../lib/Loading";
import Contribution from "./Contribution";
import FundComposition from "./FundComposition";
import { ASSET_CLASSES, Notes, pct, Provenance, Stat, usd, useGuard } from "./shared";
import TradeImpact from "./TradeImpact";

const TABS = [
  ["exposure", "Exposición"],
  ["rebalance", "Aportar y rebalancear"],
  ["shocks", "Escenarios"],
  ["trade", "Simular operación"],
  ["risk", "Riesgo histórico"],
  ["theses", "Tesis"],
];

const GUIDE = [
  ["Exposición", "Distribución por emisora, clase, sector y moneda."],
  ["Aportar y rebalancear", "Cómo repartir una aportación o acercarte a tus pesos objetivo."],
  ["Escenarios", "Impacto de cambios hipotéticos en la cartera."],
  ["Simular operación", "Qué cambia en tu cartera si compras o vendes."],
  ["Riesgo histórico", "Volatilidad, caídas y correlaciones históricas."],
  ["Tesis", "Ideas de inversión, riesgos y seguimientos."],
];
const CHART_COLORS = [1, 2, 3, 4, 5, 6, 7].map((n) => `var(--cat-${n})`).concat("var(--cat-rest)");
const THESIS_STATUS = { OPEN: "Abierta", CONFIRMED: "Confirmada", INVALIDATED: "Invalidada", CLOSED: "Cerrada" };
const STRATEGIES = { long_term: "Largo plazo", swing: "Swing", day_trading: "Day trading" };
// Se decide por la clase y no por el símbolo: existe una emisora que cotiza como CASH.
const holdingName = (p) => (p.asset_class === "CASH" ? "Efectivo" : p.display_name ?? p.ticker);

const pctRaw = (v, d = 2) => (v == null ? "—" : `${Number(v).toFixed(d)}%`);

function reconciliationNote({ comparable, difference, reason }) {
  if (reason) return reason;
  if (!comparable) return "no comparable (monedas mixtas o posiciones fuera)";
  return Number(difference) === 0 ? "coincide con el portafolio" : "no coincide con el portafolio";
}

function parsePairs(value) {
  const parsed = {};
  for (const part of String(value || "").split(",").map((x) => x.trim()).filter(Boolean)) {
    const pieces = part.split(":");
    const key = pieces[0]?.trim().toUpperCase();
    const amount = pieces[1]?.trim();
    if (pieces.length !== 2 || !key || !amount || Object.hasOwn(parsed, key)) {
      throw new Error("Usa pares únicos como AAA:40, BBB:20; revisa los valores incompletos.");
    }
    parsed[key] = amount;
  }
  return parsed;
}

function WeightTable({ title, column, groups, chart = false, note, compact = false, labels = {} }) {
  const entries = Object.entries(groups);
  const color = (i) => CHART_COLORS[Math.min(i, CHART_COLORS.length - 1)];
  const parts = entries.filter(([, v]) => Number(v.weight) > 0);
  return (
    <section className="intel-weight card">
      <h3>{title}</h3>
      {note && <p className="muted small">{note}</p>}
      {chart && parts.length > 1 && <div className="alloc-bar" aria-hidden="true">
        {entries.map(([k, v], i) => Number(v.weight) > 0 && <span key={k} style={{ flexGrow: Number(v.weight), background: color(i) }} />)}
      </div>}
    <div className={`tablewrap${compact ? " intel-issuer-table" : ""}`} tabIndex={compact ? 0 : undefined} role={compact ? "region" : undefined} aria-label={compact ? "Tabla de emisoras con desplazamiento" : undefined}>
      <table>
        <caption className="sr">{title}</caption>
        <thead><tr><th scope="col">{column}</th><th scope="col" className="num">Valor</th><th scope="col" className="num">Peso</th></tr></thead>
        <tbody>
          {entries.map(([k, v], i) => (
            <tr key={k}><th scope="row">{chart && <span className="intel-swatch" aria-hidden="true" style={{ backgroundColor: color(i) }} />}{labels[k] ?? k}{v.tickers && k !== "CASH" && <small className="src">{v.tickers.join(", ")}</small>}</th><td className="num">{usd(v.value)}</td><td className="num">{pct(v.weight)}</td></tr>
          ))}
        </tbody>
      </table>
    </div>
    </section>
  );
}

/* ------------------------------ Exposición ------------------------------ */
function Exposure() {
  const guard = useGuard();
  const [state, setState] = useState({ status: "loading" });
  const [saved, setSaved] = useState("");

  const fetchExposure = useCallback(async () => {
    try {
      return { status: "ready", data: await api("/api/v1/portfolio/exposure") };
    } catch (err) {
      return guard(err) ? null : { status: "error", message: err.message };
    }
  }, [guard]);
  useEffect(() => {
    let alive = true;
    fetchExposure().then((r) => { if (alive && r) setState(r); });
    return () => { alive = false; };
  }, [fetchExposure]);

  async function savePolicy(e) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    const body = { name: f.get("name") || "Política", objective: f.get("objective") };
    if (num(f.get("max_position_pct"))) body.max_position_pct = num(f.get("max_position_pct"));
    if (num(f.get("min_cash_pct"))) body.min_cash_pct = num(f.get("min_cash_pct"));
    if (num(f.get("max_industry_pct"))) body.max_industry_pct = num(f.get("max_industry_pct"));
    if (num(f.get("max_drawdown_pct"))) body.max_drawdown_pct = num(f.get("max_drawdown_pct"));
    for (const key of ["horizon_years", "review_months"]) if (num(f.get(key))) body[key] = num(f.get(key));
    body.restrictions = f.get("restrictions");
    let cls;
    try { cls = parsePairs(f.get("max_class_pct")); }
    catch (err) { setSaved(err.message); return; }
    if (Object.keys(cls).length) body.max_class_pct = cls;
    const current = state.data.policy; // lo que no está en el formulario se conserva
    if (current) Object.assign(body, { target_weights: current.target_weights });
    try {
      await api("/api/v1/portfolio/policies", { method: "POST", body });
      setSaved("Política guardada.");
      fetchExposure().then((r) => r && setState(r));
    } catch (err) {
      if (!guard(err)) setSaved(err.message);
    }
  }

  if (state.status === "loading") return <Loading rows={[112, 300, 240]} />;
  if (state.status === "error") return <p role="alert" className="error">{state.message}</p>;
  const d = state.data;
  if (!d.evaluable) return <div className="card empty"><h2>Sin posiciones valoradas</h2><p>{d.note}</p></div>;
  const c = d.concentration;
  const policy = d.policy;
  const limit = (key) => (policy?.[key] == null ? "" : String(Number(policy[key])));
  return (
    <div className="stack intel-exposure">
      <header><h2>Exposición</h2><p className="muted">Distribución de las posiciones valoradas por emisora, clase, sector y moneda.</p></header>
      <div className="stats">
        <Stat label="Valor total" value={usd(d.total_value_usd)} sub="incluye efectivo" />
        <Stat label="Posición mayor" value={`${holdingName(d.positions.find((p) => p.ticker === c.largest.ticker) ?? c.largest)} ${pct(c.largest.weight)}`} sub={`Top 3: ${pct(c.top3_weight)} · Top 5: ${pct(c.top5_weight)}`} />
        <Stat label="Posiciones efectivas" value={Number(c.effective_positions).toFixed(1)} sub={`de ${c.position_count} · HHI ${Number(c.hhi).toFixed(3)}`} />
        <Stat label="Conciliación" value={d.reconciliation.difference ? `Dif. ${usd(d.reconciliation.difference)}` : "—"} sub={reconciliationNote(d.reconciliation)} />
      </div>
      {d.breaches.length > 0 && (
        <div className="card">
          <h2>Incumplimientos de tu política</h2>
          <ul className="pending-list">
            {d.breaches.map((b) => (
              <li key={`${b.type}-${b.subject}`}>
                {b.type === "min_cash" ? "Efectivo por debajo del mínimo" : b.type === "position" ? `Posición ${b.subject} sobre el límite` : b.type === "industry" ? `Sector ${b.subject} sobre el límite` : `Clase ${ASSET_CLASSES[b.subject] ?? b.subject} sobre el límite`}:
                {" "}{pctRaw(b.weight_pct)} (límite {pctRaw(b.limit_pct)}; exceso {pctRaw(b.excess_pct)})
              </li>
            ))}
          </ul>
        </div>
      )}
      <div className="intel-exposure-grid">
        <WeightTable title="Por emisora" column="Emisora" compact groups={Object.fromEntries(d.positions.map((p) => [holdingName(p), p]))} />
        <WeightTable title="Por clase de activo" column="Clase" groups={d.by_asset_class} labels={ASSET_CLASSES} chart />
        <WeightTable title="Por sector" column="Sector" groups={d.by_industry} labels={ASSET_CLASSES} chart note="Agrupación propia de la app, no una clasificación oficial. Un fondo no se reparte entre los sectores de lo que contiene." />
        <WeightTable title="Por moneda" column="Moneda" groups={d.by_currency} chart />
      </div>
      <FundComposition data={d.etf_look_through} guard={guard} onSaved={() => fetchExposure().then((r) => r && setState(r))} />
      <Notes items={[...(d.warnings ?? []), d.disclaimer]} />
      <Provenance data={d} />

      <section className="card intel-policy-guide" aria-labelledby="intel-policy-guide-title">
        <h2 id="intel-policy-guide-title">¿Para qué sirve la política?</h2>
        <p>Define límites de referencia para revisar la concentración de tu cartera. El análisis avisa si una posición, un sector o una clase supera su máximo, o si el efectivo queda por debajo del mínimo indicado. La caída máxima tolerable se compara en «Riesgo histórico». Si pones cada cuánto revisarla, te lo recuerda en «Qué revisar hoy»; el horizonte y las restricciones son notas tuyas, la app no los evalúa.</p>
        <p>Los porcentajes que dejes vacíos no establecen un límite. Los valores de ejemplo en gris no se guardan como datos. El formulario trae los límites que tienes hoy: cambia solo lo que quieras. Cada guardado crea una versión nueva; no compra, vende ni modifica tus posiciones.</p>
        <p className="muted small">Para máximos por clase escribe pares como <strong>CRYPTO:10, ETF:30</strong>. Clases admitidas: STOCK (acciones), ADR, ETF, CRYPTO (cripto) y CASH (efectivo). Los límites por clase no son objetivos de rebalanceo.</p>
      </section>
      <form key={policy?.id ?? "nueva"} className="card form" onSubmit={savePolicy}>
        <fieldset>
          <legend>Política (se guarda una versión nueva)</legend>
          <label className="field"><span>Nombre</span><input name="name" placeholder="Prudente" defaultValue={policy?.name ?? ""} /></label>
          <label className="field"><span>Objetivo</span>
            <select name="objective" defaultValue={policy?.objective ?? "mixed"}><option value="growth">Crecimiento</option><option value="dividends">Dividendos</option><option value="mixed">Mixta</option></select></label>
          <label className="field"><span>Máximo por posición (%)</span><input name="max_position_pct" placeholder="25" defaultValue={limit("max_position_pct")} /></label>
          <label className="field"><span>Máximo por sector (%)</span><input name="max_industry_pct" placeholder="35" defaultValue={limit("max_industry_pct")} /></label>
          <label className="field"><span>Efectivo mínimo (%)</span><input name="min_cash_pct" placeholder="5" defaultValue={limit("min_cash_pct")} /></label>
          <label className="field"><span>Caída máxima tolerable (%)</span><input name="max_drawdown_pct" placeholder="20" defaultValue={limit("max_drawdown_pct")} /></label>
          <label className="field"><span>Máximo por clase</span><input name="max_class_pct" placeholder="CRYPTO:10, ETF:30" defaultValue={Object.entries(policy?.max_class_pct ?? {}).map(([k, v]) => `${k}:${Number(v)}`).join(", ")} /></label>
          <label className="field"><span>Horizonte (años)</span><input name="horizon_years" inputMode="numeric" placeholder="10" defaultValue={limit("horizon_years")} /></label>
          <label className="field"><span>Revisarla cada (meses)</span><input name="review_months" inputMode="numeric" placeholder="6" defaultValue={limit("review_months")} /></label>
          <label className="field"><span>Restricciones personales</span><textarea name="restrictions" rows={2} maxLength={500} placeholder="Lo que no quieres tener, en tus palabras" defaultValue={policy?.restrictions ?? ""} /></label>
        </fieldset>
        <div className="row-actions"><button type="submit">Guardar política</button>{saved && <span role="status">{saved}</span>}</div>
      </form>
    </div>
  );
}

/* ------------------------------ Rebalanceo ------------------------------ */
function Rebalance() {
  const guard = useGuard();
  const [state, setState] = useState({ status: "idle" });

  async function run(e) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    const body = { allow_sells: !!f.get("allow_sells") };
    if (num(f.get("contribution"))) body.contribution = num(f.get("contribution"));
    if (num(f.get("commission"))) body.commission_per_trade = num(f.get("commission"));
    let targets;
    try { targets = parsePairs(f.get("targets")); }
    catch (err) { setState({ status: "error", message: err.message }); return; }
    if (Object.keys(targets).length) body.targets = targets;
    setState({ status: "loading" });
    try {
      setState({ status: "ready", data: await api("/api/v1/portfolio/rebalance-preview", { method: "POST", body }) });
    } catch (err) {
      if (!guard(err)) setState({ status: "error", message: err.message });
    }
  }

  const d = state.status === "ready" ? state.data : null;
  return (
    <div className="stack">
      <Contribution />
      <form className="card form" onSubmit={run} aria-labelledby="rebalance-title">
        <h2 id="rebalance-title">Acercarte a tus pesos objetivo</h2>
        <fieldset>
          <legend>Pesos objetivo (deja vacío para usar tu política)</legend>
          <label className="field"><span>Objetivos (%)</span><input name="targets" placeholder="AAA:40, BNK:20, GLD:20" /></label>
          <label className="field"><span>Aportación nueva (USD)</span><input name="contribution" placeholder="200" /></label>
          <label className="field"><span>Comisión por operación (USD)</span><input name="commission" placeholder="0" /></label>
          <label className="check"><input type="checkbox" name="allow_sells" /> Permitir ventas (por defecto solo se compra con la aportación)</label>
        </fieldset>
        <button type="submit" disabled={state.status === "loading"}>{state.status === "loading" ? "Calculando…" : "Calcular propuesta"}</button>
      </form>
      {state.status === "error" && <p role="alert" className="error">{state.message}</p>}
      {d && (
        <>
          <p className="notice warn" role="note">{d.disclaimer} Objetivos de: {d.targets_source}.</p>
          <div className="stats">
            <Stat label="Compras" value={usd(d.summary.buys_usd)} />
            <Stat label="Ventas" value={usd(d.summary.sells_usd)} />
            <Stat label="Efectivo después" value={usd(d.summary.cash_after_usd)} sub={`objetivo ${usd(d.summary.cash_target_usd)}`} />
            <Stat label="Desviación residual máx." value={pctRaw(d.summary.max_residual_drift_pct)} />
          </div>
          <div className="tablewrap">
            <table>
              <caption className="sr">Operaciones teóricas</caption>
              <thead><tr><th scope="col">Emisora</th><th scope="col">Acción</th><th scope="col" className="num">Títulos</th><th scope="col" className="num">Monto</th><th scope="col" className="num">Peso actual</th><th scope="col" className="num">Objetivo</th><th scope="col" className="num">Después</th></tr></thead>
              <tbody>
                {d.trades.map((t) => (
                  <tr key={t.ticker}>
                    <th scope="row">{t.ticker}</th>
                    <td>{t.side === "BUY" ? "Comprar" : t.side === "SELL" ? "Vender" : "—"}</td>
                    <td className="num">{t.side ? Number(t.shares).toString() : "—"}</td>
                    <td className="num">{t.side ? usd(t.amount) : "—"}</td>
                    <td className="num">{pctRaw(t.current_weight_pct, 1)}</td>
                    <td className="num">{t.target_weight_pct == null ? "sin objetivo" : pctRaw(t.target_weight_pct, 1)}</td>
                    <td className="num">{t.post_weight_pct == null ? "—" : pctRaw(t.post_weight_pct, 1)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Notes items={d.warnings} />
          <Provenance data={d} />
        </>
      )}
    </div>
  );
}

/* -------------------------------- Shocks -------------------------------- */
function Shocks() {
  const guard = useGuard();
  const [presets, setPresets] = useState([]);
  const [state, setState] = useState({ status: "idle" });

  useEffect(() => {
    api("/api/v1/portfolio/scenarios/presets").then(setPresets).catch((err) => guard(err));
  }, [guard]);

  async function run(e) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    const body = {};
    // Medio shock no se ignora: el resultado parecería incluirlo.
    if (Boolean(num(f.get("target"))) !== Boolean(num(f.get("pct")))) {
      setState({ status: "error", message: "Para un shock propio indica el objetivo y su variación." });
      return;
    }
    if (f.get("preset")) body.preset = f.get("preset");
    if (num(f.get("target")) && num(f.get("pct"))) body.shocks = [{ target: f.get("target").trim(), pct: num(f.get("pct")) }];
    if (num(f.get("fx"))) body.fx_usd_mxn_pct = num(f.get("fx"));
    setState({ status: "loading" });
    try {
      setState({ status: "ready", data: await api("/api/v1/portfolio/scenarios", { method: "POST", body }) });
    } catch (err) {
      if (!guard(err)) setState({ status: "error", message: err.message });
    }
  }

  const d = state.status === "ready" ? state.data : null;
  return (
    <div className="stack">
      <form className="card form" onSubmit={run}>
        <fieldset>
          <legend>Escenario determinista</legend>
          <label className="field"><span>Preset</span>
            <select name="preset" defaultValue=""><option value="">— ninguno —</option>{presets.map((p) => (<option key={p.id} value={p.id}>{p.label}</option>))}</select></label>
          <label className="field"><span>Shock propio: objetivo</span><input name="target" placeholder="AAA, class:CRYPTO o all" /></label>
          <label className="field"><span>Variación (%)</span><input name="pct" placeholder="-15" /></label>
          <label className="field"><span>USD/MXN (%)</span><input name="fx" placeholder="5" /></label>
        </fieldset>
        <button type="submit" disabled={state.status === "loading"}>Simular</button>
      </form>
      {state.status === "error" && <p role="alert" className="error">{state.message}</p>}
      {d && (
        <>
          <div className="stats">
            <Stat label="Antes" value={usd(d.before_usd)} />
            <Stat label="Después" value={usd(d.after_usd)} sub={`${usd(d.change_usd)} (${pctRaw(d.change_pct)})`} />
            {d.mxn_view && (
              <Stat label="En MXN" value={fmtMoney(d.mxn_view.change_mxn, "MXN")}
                sub={`activo ${fmtAmount(d.mxn_view.asset_component_mxn, "MXN")} · cambiario ${fmtAmount(d.mxn_view.fx_component_mxn, "MXN")}`} />
            )}
          </div>
          <div className="tablewrap">
            <table>
              <caption className="sr">Impacto por posición</caption>
              <thead><tr><th scope="col">Posición</th><th scope="col" className="num">Antes</th><th scope="col" className="num">Después</th><th scope="col" className="num">Cambio</th></tr></thead>
              <tbody>
                {d.positions.map((p) => (
                  <tr key={p.ticker}><th scope="row">{holdingName(p)}</th><td className="num">{usd(p.before_usd)}</td><td className="num">{usd(p.after_usd)}</td><td className="num">{pctRaw(p.change_pct)}</td></tr>
                ))}
              </tbody>
            </table>
          </div>
          <Notes items={d.assumptions} />
          <Provenance data={d} />
        </>
      )}
    </div>
  );
}

/* --------------------------------- Riesgo -------------------------------- */
const fallNote = (f) => f.trough_date == null ? "sin caídas en la ventana"
  : `${usd(f.value_usd)} sobre tu valor actual · del ${fmtDay(f.peak_date)} al ${fmtDay(f.trough_date)} · ${f.recovered_date ? `recuperada el ${fmtDay(f.recovered_date)}` : "sin recuperar en la ventana"}`;

function Risk() {
  const guard = useGuard();
  const [state, setState] = useState({ status: "loading" });
  const [win, setWin] = useState("365");

  const fetchRisk = useCallback(
    async (w) => {
      try {
        return { status: "ready", data: await api(`/api/v1/portfolio/risk?window_days=${encodeURIComponent(w)}`) };
      } catch (err) {
        return guard(err) ? null : { status: "error", message: err.message };
      }
    },
    [guard],
  );
  useEffect(() => {
    let alive = true;
    fetchRisk("365").then((r) => { if (alive && r) setState(r); });
    return () => { alive = false; };
  }, [fetchRisk]);

  function recalc(e) {
    e.preventDefault();
    setState({ status: "loading" });
    fetchRisk(win).then((r) => r && setState(r));
  }

  const d = state.status === "ready" ? state.data : null;
  const loss = d?.portfolio?.daily_losses;
  const fall = d?.portfolio?.worst_fall;
  const shares = d?.portfolio?.risk_shares;
  const tickers = d?.correlation_matrix ? Object.keys(d.correlation_matrix) : [];
  return (
    <div className="stack">
      <form className="row-actions" onSubmit={recalc}>
        <label htmlFor="win">Ventana (días)</label>
        <input id="win" value={win} onChange={(e) => setWin(e.target.value)} inputMode="numeric" size={6} />
        <button type="submit" className="ghost">Recalcular</button>
      </form>
      {state.status === "loading" && <p role="status">Calculando…</p>}
      {state.status === "error" && <p role="alert" className="error">{state.message}</p>}
      {d && !d.evaluable && <div className="card empty"><h2>Sin historial</h2><p>{d.note ?? "Descárgalo en Técnico con «Actualizar acciones de mi cartera»."}</p><Notes items={d.warnings} /><Provenance data={d} /></div>}
      {d?.evaluable && (
        <>
          <div className="stats">
            {d.portfolio && <Stat label="Volatilidad del portafolio" value={pct(d.portfolio.annualized_volatility)} sub={`anualizada · ${d.portfolio.observations} días · cobertura ${pct(d.portfolio.covered_share_of_invested, 0)}`} />}
            {d.portfolio && <Stat label="Beneficio de diversificar" value={pct(d.portfolio.diversification_benefit)} sub="vs. promedio ponderado de sus activos" />}
            {d.portfolio && <Stat label="Sensibilidad al mercado (beta)" value={d.portfolio.beta == null ? "—" : Number(d.portfolio.beta).toFixed(2)} sub={d.portfolio.beta == null ? "no evaluable" : `por cada 1% que se movió el S&P 500 (${d.index})`} />}
            {fall && <Stat label="Mayor caída de tu cartera de hoy" value={pct(fall.value)} sub={fallNote(fall)} />}
            {loss && <Stat label="Un día malo (VaR 95%)" value={usd(loss.var_95_usd)} sub={`${pct(loss.var_95)}: 1 de cada 20 días perdió eso o más`} />}
            {loss && <Stat label="Promedio de los peores días" value={usd(loss.expected_shortfall_95_usd)} sub={`${pct(loss.expected_shortfall_95)}: media del peor 5% (${plural(loss.tail_days, "día", "días")})`} />}
            {loss && <Stat label="Peor día" value={pct(loss.worst_day.return)} sub={fmtDay(loss.worst_day.date)} />}
            <Stat label="Correlación promedio" value={d.average_pairwise_correlation == null ? "—" : Number(d.average_pairwise_correlation).toFixed(2)} sub={`ventana ${d.window.from} → ${d.window.to}`} />
          </div>
          {fall?.limit_pct != null && <p role="status" className={fall.over_limit ? "error" : "muted"}>{fall.over_limit ? `Tu cartera de hoy habría caído ${pct(-fall.value)} en esta ventana, más que el ${pctRaw(fall.limit_pct)} que pusiste como tolerable en tu política.` : `La mayor caída de esta ventana no supera el ${pctRaw(fall.limit_pct)} que pusiste como tolerable en tu política.`}</p>}
          <div className="tablewrap">
            <table>
              <caption className="sr">Riesgo por emisora</caption>
              <thead><tr><th scope="col">Emisora</th><th scope="col" className="num">Volatilidad anual</th><th scope="col" className="num">Caída máxima</th><th scope="col" className="num">Beta</th><th scope="col" className="num">Parte del riesgo</th><th scope="col" className="num">Retorno ventana</th><th scope="col" className="num">Días</th></tr></thead>
              <tbody>
                {Object.entries(d.assets).map(([t, a]) => (
                  <tr key={t}><th scope="row">{t}</th><td className="num">{pct(a.annualized_volatility)}</td><td className="num">{pct(a.max_drawdown)}</td><td className="num">{a.beta == null ? "—" : Number(a.beta).toFixed(2)}</td><td className="num">{shares?.[t] == null ? "—" : pct(shares[t])}</td><td className="num">{pct(a.return_over_window)}</td><td className="num">{a.observations}</td></tr>
                ))}
              </tbody>
            </table>
          </div>
          {tickers.length > 1 && (
            <div className="tablewrap">
              <table>
                <caption className="sr">Matriz de correlaciones</caption>
                <thead><tr><th scope="col">Correl.</th>{tickers.map((t) => (<th key={t} scope="col" className="num">{t}</th>))}</tr></thead>
                <tbody>
                  {tickers.map((a) => (
                    <tr key={a}><th scope="row">{a}</th>{tickers.map((b) => (<td key={b} className="num">{d.correlation_matrix[a][b] == null ? "—" : Number(d.correlation_matrix[a][b]).toFixed(2)}</td>))}</tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {shares && <p className="muted small">«Parte del riesgo» dice cuánto de los altibajos de tu cartera viene de cada emisora, según su peso y cómo se mueve con las demás. Suma 100%; si es negativa, los reduce.</p>}
          {d.portfolio && <p className="muted small">Estas medidas aplican a tu cartera de hoy los cambios diarios del {fmtDay(d.portfolio.from)} al {fmtDay(d.portfolio.to)}, sin comisiones ni compras o ventas. Una pérdida futura puede ser mayor que cualquiera de estas.</p>}
          <Notes items={[...d.warnings, d.disclaimer]} />
          <Provenance data={d} />
        </>
      )}
    </div>
  );
}

/* ---------------------------------- Tesis --------------------------------- */
const thesisTicker = (i) => {
  const ticker = i.identifiers?.find((x) => x.kind === "TICKER")?.value;
  return ticker && ticker !== i.name ? `${ticker} · ${i.name}` : i.name;
};

function Theses() {
  const guard = useGuard();
  const [list, setList] = useState(null);
  const [open, setOpen] = useState(null);
  const [msg, setMsg] = useState("");
  const [instruments, setInstruments] = useState([]);

  useEffect(() => {
    let alive = true;
    api("/api/v1/instruments")
      .then((data) => { if (alive) setInstruments(Array.isArray(data) ? data : data.results ?? []); })
      .catch((err) => { if (alive && !guard(err)) setMsg(`No se pudieron cargar las emisoras: ${err.message}`); });
    return () => { alive = false; };
  }, [guard]);

  const fetchList = useCallback(async () => {
    try {
      return { list: await api("/api/v1/portfolio/theses") };
    } catch (err) {
      return guard(err) ? null : { error: err.message };
    }
  }, [guard]);
  const apply = (r) => {
    if (!r) return;
    if (r.list) setList(r.list);
    else setMsg(r.error);
  };
  useEffect(() => {
    let alive = true;
    fetchList().then((r) => { if (alive) apply(r); });
    return () => { alive = false; };
  }, [fetchList]);
  const reload = () => fetchList().then(apply);

  async function create(e) {
    e.preventDefault();
    const form = e.currentTarget;
    const f = new FormData(form);
    const body = { title: f.get("title"), thesis: f.get("thesis"), risks: f.get("risks"), invalidation: f.get("invalidation"), horizon: f.get("horizon"), strategy: f.get("strategy") };
    if (f.get("instrument")) body.instrument = f.get("instrument");
    try {
      await api("/api/v1/portfolio/theses", { method: "POST", body });
      form.reset();
      setMsg("Tesis guardada (no se puede editar; agrega seguimientos).");
      reload();
    } catch (err) {
      if (!guard(err)) setMsg(err.message);
    }
  }

  async function show(id) {
    try {
      setOpen(await api(`/api/v1/portfolio/theses/${id}`));
    } catch (err) {
      if (!guard(err)) setMsg(err.message);
    }
  }

  async function follow(e) {
    e.preventDefault();
    const form = e.currentTarget;
    const f = new FormData(form);
    try {
      await api(`/api/v1/portfolio/theses/${open.id}/follow-ups`, { method: "POST", body: { status: f.get("status"), note: f.get("note") } });
      form.reset();
      show(open.id);
      reload();
    } catch (err) {
      if (!guard(err)) setMsg(err.message);
    }
  }

  return (
    <div className="stack">
      <form className="card form" onSubmit={create}>
        <fieldset>
          <legend>Nueva tesis (inmutable)</legend>
          <label className="field"><span>Título</span><input name="title" required /></label>
          <label className="field"><span>Emisora (opcional)</span>
            <select name="instrument" defaultValue=""><option value="">Ninguna</option>{instruments.map((i) => <option key={i.id} value={i.id}>{thesisTicker(i)}</option>)}</select>
            <small className="muted">Guarda el último precio disponible para comparar después</small></label>
          <label className="field"><span>Estrategia</span>
            <select name="strategy" defaultValue="long_term"><option value="long_term">Largo plazo</option><option value="swing">Swing</option><option value="day_trading">Day trading</option></select></label>
          <label className="field"><span>Horizonte</span><input name="horizon" placeholder="3 años" /></label>
          <label className="field"><span>Tesis</span><textarea name="thesis" required rows={3} /></label>
          <label className="field"><span>Riesgos</span><textarea name="risks" required rows={2} /></label>
          <label className="field"><span>Qué la invalidaría</span><textarea name="invalidation" required rows={2} /></label>
        </fieldset>
        <div className="row-actions"><button type="submit">Guardar tesis</button>{msg && <span role="status">{msg}</span>}</div>
      </form>

      {list && list.length === 0 && <div className="card empty"><h2>Sin tesis</h2><p>Escribe por qué compras y qué te haría cambiar de opinión.</p></div>}
      {list && list.length > 0 && (
        <div className="tablewrap">
          <table>
            <caption className="sr">Tesis</caption>
            <thead><tr><th scope="col">Título</th><th scope="col">Estado</th><th scope="col">Estrategia</th><th scope="col" className="num">Seguimientos</th><th scope="col"></th></tr></thead>
            <tbody>
              {list.map((t) => (
                <tr key={t.id}>
                  <th scope="row">{t.title}</th><td>{THESIS_STATUS[t.status] ?? t.status}</td><td>{STRATEGIES[t.strategy] ?? t.strategy}</td><td className="num">{t.follow_ups}</td>
                  <td><button type="button" className="ghost" onClick={() => show(t.id)}>Abrir</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {open && (
        <section className="card stack" aria-label="Detalle de la tesis">
          <h2>{open.title}</h2>
          <p><strong>Tesis:</strong> {open.thesis}</p>
          <p><strong>Riesgos:</strong> {open.risks}</p>
          <p><strong>La invalidaría:</strong> {open.invalidation}</p>
          <p className="muted">Precio al escribirla: {open.price ? `${fmtMoney(open.price, open.currency)} (${providerLabel(open.price_source.provider)}, ${fmtDate(open.price_source.observed_at)})` : "sin precio"}</p>
          <ul className="pending-list">
            {open.follow_ups.map((f) => (
              <li key={f.id}>{THESIS_STATUS[f.status] ?? f.status}: {f.note}{f.change_since_thesis != null ? ` — ${pct(f.change_since_thesis)} desde la tesis` : ""}</li>
            ))}
          </ul>
          <form className="row-actions" onSubmit={follow}>
            <select name="status" defaultValue="OPEN"><option value="OPEN">Abierta</option><option value="CONFIRMED">Confirmada</option><option value="INVALIDATED">Invalidada</option><option value="CLOSED">Cerrada</option></select>
            <input name="note" placeholder="Seguimiento" required size={40} />
            <button type="submit" className="ghost">Agregar seguimiento</button>
          </form>
        </section>
      )}
    </div>
  );
}

const PANELS = { exposure: Exposure, rebalance: Rebalance, shocks: Shocks, trade: TradeImpact, risk: Risk, theses: Theses };

export default function Inteligencia() {
  const [tab, setTab] = useState("exposure");
  const tabsRef = useRef({});
  const Panel = PANELS[tab];
  function navigateTabs(event, index) {
    if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
    event.preventDefault();
    const next = event.key === "Home" ? 0 : event.key === "End" ? TABS.length - 1 : (index + (event.key === "ArrowRight" ? 1 : -1) + TABS.length) % TABS.length;
    setTab(TABS[next][0]);
    tabsRef.current[TABS[next][0]]?.focus();
  }
  return (
    <main className="wrap intelligence-page">
      <header className="top">
        <div>
          <h1>Inteligencia de portafolio</h1>
          <p className="muted">Exposición, rebalanceo, escenarios, simulación de operaciones, riesgo histórico y diario de tesis. No es asesoría de inversión.</p>
        </div>
        <nav className="actions" aria-label="Principal"><Link className="btn ghost" href="/">Portafolio</Link></nav>
      </header>
      <section className="card intel-guide" aria-labelledby="intel-guide-title">
        <h2 id="intel-guide-title">¿Para qué sirve esta vista?</h2>
        <p>Explora la composición de tu cartera y analiza alternativas con seis herramientas.</p>
        <dl>{GUIDE.map(([title, description]) => <div key={title}><dt>{title}</dt><dd>{description}</dd></div>)}</dl>
        <p className="intel-disclaimer">Investigación personal · No es asesoría de inversión. Los escenarios son hipotéticos, no predicciones; el rebalanceo no ejecuta operaciones.</p>
      </section>
      <div className="intel-tabs" role="tablist" aria-label="Secciones">
        {TABS.map(([key, label], index) => (
          <button key={key} id={`intel-tab-${key}`} ref={(node) => { tabsRef.current[key] = node; }} role="tab" aria-selected={tab === key} aria-controls="intel-panel" tabIndex={tab === key ? 0 : -1} className={tab === key ? "" : "ghost"} onKeyDown={(event) => navigateTabs(event, index)} onClick={() => setTab(key)}>{label}</button>
        ))}
      </div>
      <MotionPanel key={tab} className="intel-panel" role="tabpanel" id="intel-panel" aria-labelledby={`intel-tab-${tab}`} tabIndex={0}><Panel /></MotionPanel>
    </main>
  );
}
