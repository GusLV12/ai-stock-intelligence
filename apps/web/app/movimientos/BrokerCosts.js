"use client";

import { useEffect, useState } from "react";
import { api, fmtAmount, fmtDay, fmtNumber, numText, plural } from "../lib/api";

const KINDS = { DEPOSIT: "Depósito", WITHDRAWAL: "Retiro" };
const EMPTY = { event: "", pesos: "", day: "" };
const rate4 = (value) => Number(value).toFixed(4);

function Figure({ label, value, sub }) {
  return <div className="portfolio-figure"><dt>{label}</dt><dd>{value}</dd>{sub && <dd className="portfolio-figure-sub">{sub}</dd>}</div>;
}

// Es un costo: sin verde ni rojo. Un cambio mejor que el FIX se dice con palabras, no con un signo.
const costText = (value) => `${fmtAmount(Math.abs(Number(value)), "MXN")}${Number(value) < 0 ? " a tu favor" : ""}`;

function Years({ currency, data }) {
  return <details>
    <summary>Comisiones por año</summary>
    <div className="data-table"><div className="tablewrap"><table>
      <caption className="sr">Comisiones por año en {currency}</caption>
      <thead><tr><th scope="col">Año</th><th scope="col" className="num col-wide">Operaciones</th><th scope="col" className="num">Comprado y vendido</th><th scope="col" className="num">Comisión</th></tr></thead>
      <tbody>{data.years.map((y) => <tr key={y.year}>
        <th scope="row">{y.year}</th>
        <td className="num col-wide">{y.count}</td>
        <td className="num">{fmtAmount(y.traded, currency)}</td>
        <td className="num">{fmtAmount(y.fees, currency)}<small className="src">{y.pct == null ? "—" : `${fmtNumber(y.pct)}%`}</small></td>
      </tr>)}</tbody>
    </table></div></div>
  </details>;
}

function Exchange({ data, onChange }) {
  const [form, setForm] = useState(EMPTY);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const set = (name) => (e) => setForm((old) => ({ ...old, [name]: e.target.value }));

  async function send(id, options) {
    setBusy(true); setError("");
    try { onChange(await api(`/api/v1/portfolio/broker-costs/${id}`, options)); setForm(EMPTY); }
    catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }
  function submit(e) {
    e.preventDefault();
    send(form.event, { method: "PUT", body: { pesos: numText(form.pesos), exchanged_on: form.day || null } });
  }

  return <div className="broker-exchange">
    <p className="muted small">Tus estados de cuenta solo dicen cuántos dólares llegaron. Busca en GBM cuántos pesos salieron ese día y anótalos aquí; con tres o cuatro cambios ya se ve el patrón.</p>
    {data.pending.length > 0 && <form aria-label="Anotar los pesos de un cambio" onSubmit={submit}>
      <div className="capture-fields">
        <label className="field"><span>Movimiento en dólares</span><select value={form.event} onChange={set("event")} required>
          <option value="">Elige uno</option>
          {data.pending.map((p) => <option key={p.id} value={p.id}>{fmtDay(p.date)} · {KINDS[p.kind]} de {fmtAmount(p.amount, "USD")}</option>)}
        </select></label>
        <label className="field"><span>Pesos (MXN)</span><input inputMode="decimal" value={form.pesos} onChange={set("pesos")} autoComplete="off" required /></label>
        <label className="field"><span>Día del cambio (opcional)</span><input type="date" value={form.day} onChange={set("day")} /></label>
      </div>
      <div className="row-actions"><button type="submit" disabled={busy}>{busy ? "Guardando…" : "Guardar pesos"}</button></div>
    </form>}
    {error && <p role="alert" className="notice warn">{error}</p>}
    {data.rows.length > 0 && <div className="data-table"><div className="tablewrap"><table>
      <caption className="sr">Cambios de pesos y dólares que has anotado</caption>
      <thead><tr><th scope="col">Cambio</th><th scope="col" className="num col-wide">Dólares</th><th scope="col" className="num col-wide">Pesos</th><th scope="col" className="num">Dólar</th><th scope="col" className="num">Costo</th><th scope="col"><span className="sr">Acción</span></th></tr></thead>
      <tbody>{data.rows.map((r) => <tr key={r.id}>
        <th scope="row">{KINDS[r.kind]}<small className="src">{fmtDay(r.exchanged_on ?? r.date)}</small></th>
        <td className="num col-wide">{fmtAmount(r.amount, "USD")}</td>
        <td className="num col-wide">{fmtAmount(r.pesos, "MXN")}</td>
        <td className="num">{rate4(r.rate)}<small className="src">{r.fix ? `FIX ${rate4(r.fix)}` : "Sin FIX guardado"}</small></td>
        <td className="num">{r.cost == null ? "—" : costText(r.cost)}{r.cost_pct != null && <small className="src">{fmtNumber(Math.abs(Number(r.cost_pct)))}%</small>}</td>
        <td className="row-action"><button type="button" className="quiet" disabled={busy} onClick={() => send(r.id, { method: "DELETE" })} aria-label={`Quitar los pesos del ${KINDS[r.kind].toLowerCase()} del ${fmtDay(r.date)}`}>Quitar</button></td>
      </tr>)}</tbody>
    </table></div></div>}
    <p className="muted small">El FIX es una referencia, no un precio al que GBM deba venderte. Si no pones el día del cambio se usa el del registro, que puede ser posterior. Los pesos son una nota: no cambian tu libro.</p>
  </div>;
}

/** Comisiones del libro y, con los pesos que anote el usuario, lo que cuesta cambiar a dólares. */
export default function BrokerCosts({ revision }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [open, setOpen] = useState(false);
  useEffect(() => {
    let alive = true;
    api("/api/v1/portfolio/broker-costs")
      .then((d) => { if (alive) { setData(d); setError(""); } })
      .catch((e) => { if (alive) setError(e.message); });
    return () => { alive = false; };
  }, [revision]);
  if (error && !data) return <p className="notice warn" role="status">No se pudo cargar lo que te cobra tu broker: {error}</p>;
  if (!data) return null;
  const { commissions, exchange } = data;
  const currencies = Object.keys(commissions).sort();
  const dollars = exchange.rows.length + exchange.pending.length > 0;
  if (!currencies.length && !dollars) return null;
  const s = exchange.summary;
  return <section className="card stock-results broker-costs" aria-labelledby="broker-costs-title">
    <h2 id="broker-costs-title">Lo que te cobra tu broker</h2>
    <dl>
      {currencies.map((c) => <Figure key={c} label="Comisiones" value={`${fmtAmount(commissions[c].fees, c)} ${c}`}
        sub={`${commissions[c].pct == null ? "" : `${fmtNumber(commissions[c].pct)}% de lo que compraste y vendiste, en `}${plural(commissions[c].count, "operación", "operaciones")}; ya están descontadas de tu ganancia`} />)}
      {dollars && <Figure label="Cambio de pesos a dólares" value={s ? `${costText(s.cost)}${Number(s.cost) < 0 ? "" : " MXN"}` : "Sin datos"}
        sub={s ? `${fmtNumber(Math.abs(Number(s.pct)))}% frente al FIX, en ${plural(s.count, "cambio anotado", "cambios anotados")} de ${exchange.rows.length + exchange.pending.length}` : "Falta saber cuántos pesos salieron de tu cuenta"} />}
    </dl>
    {currencies.map((c) => <Years key={c} currency={c} data={commissions[c]} />)}
    {currencies.some((c) => commissions[c].estimated > 0) && <p className="muted small">No cuenta {plural(currencies.reduce((n, c) => n + commissions[c].estimated, 0), "operación estimada", "operaciones estimadas")}: su comisión se sabrá con el estado de cuenta.</p>}
    {dollars && <div><button type="button" className="ghost" aria-expanded={open} onClick={() => setOpen((v) => !v)}>{open ? "Cerrar cambios a dólares" : "Anotar los pesos que cambiaste"}</button></div>}
    {open && <Exchange data={exchange} onChange={(next) => setData((old) => ({ ...old, exchange: next }))} />}
  </section>;
}
