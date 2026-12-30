"use client";

import Link from "next/link";
import { useState } from "react";
import { api, fmtAmount, fmtDate, fmtDay, fmtMoney, fmtNumber, fmtSigned, plural, providerLabel } from "../lib/api";
import { ASSET_CLASSES } from "../inteligencia/shared";
import { CONCLUSIONS } from "../lib/conclusions";

const pct = (fraction) => `${fmtNumber(Number(fraction) * 100)}\u00a0%`;
const signed = (fraction) => fmtSigned(Number(fraction) * 100, "\u00a0%");
const distance = (fraction, up, down) => `${pct(Math.abs(Number(fraction)))} ${Number(fraction) >= 0 ? up : down}`;

function valueText(v, currency) {
  if (!v) return <>Sin valuación guardada. <Link href="/fair-value">Calcularla en Fair Value</Link></>;
  if (v.central == null) return `Tu valuación del ${fmtDay(v.date)} no dio un valor central.`;
  const range = v.low != null && v.high != null && v.low !== v.high ? `, con un rango de ${fmtAmount(v.low, currency)} a ${fmtAmount(v.high, currency)}` : "";
  return `${fmtMoney(v.central, currency)}${range}, según tu valuación del ${fmtDay(v.date)}.${v.margin == null ? "" : ` El precio está ${distance(v.margin, "por debajo", "por encima")} de ese valor.`}`;
}

function peersText(own, peers) {
  if (own.reason) return own.reason;
  const { recent } = own, medians = peers.median_recent;
  const parts = [["pe", "P/E"], ["ev_ebitda", "EV/EBITDA"], ["ps", "P/S"]]
    .filter(([key]) => recent[key] != null)
    .map(([key, label]) => `${label} ${fmtNumber(recent[key])}${medians[key] == null ? "" : ` (parecidas: ${fmtNumber(medians[key])})`}`);
  return parts.length ? `${parts.join(" · ")}. ${recent.basis === "TTM" ? "Últimos 12 meses" : `Ejercicio ${own.fiscal_year}`}.` : "Sin múltiplos que se puedan calcular.";
}

function businessText(rows) {
  const last = rows?.[0];
  if (!last) return null;
  const parts = [["operating_margin", "Margen"], ["roic", "ROIC"], ["cash_conversion", "Efectivo"]]
    .filter(([key]) => last[key] != null).map(([key, label]) => `${label} ${pct(last[key])}`);
  return parts.length ? `Ejercicio ${last.fiscal_year}: ${parts.join(" · ")}.` : null;
}

function trendText(t) {
  if (!t) return "Sin cierres guardados.";
  const average = t.from_average == null ? `Hacen falta 200 sesiones para la media y hay ${t.sessions}.` : `Cerró ${distance(t.from_average, "por encima", "por debajo")} de su media de 200 sesiones.`;
  return `${average}${t.rsi == null ? "" : ` RSI de 14 sesiones: ${Number(t.rsi).toFixed(0)}.`} Cierre del ${fmtDay(t.date)}${t.stale ? ", atrasado" : ""}, ${providerLabel(t.provider)}.`;
}

function placeText(p, ticker) {
  if (!p) return "Sin posiciones valoradas con las que compararla.";
  if (p.excluded) return "La tienes, pero le falta un precio o un tipo de cambio: no se puede calcular su peso.";
  const own = Number(p.weight) > 0 ? `${ticker} pesa ${pct(p.weight)}` : `No tienes ${ticker}`;
  const sector = p.sector ? ` y su sector (${p.sector.toLowerCase()}), ${pct(p.sector_weight)}` : "";
  const limit = !p.has_policy ? " No has guardado tu política, así que no hay límites que comparar."
    : p.breaches.length ? ` Pasas tu máximo en ${p.breaches.map((b) => `${ASSET_CLASSES[b.subject] ?? b.subject} (${fmtNumber(b.limit_pct)} %)`).join(" y ")}.`
      : p.limit != null ? ` Tu máximo por emisora es ${fmtNumber(p.limit)} %.` : "";
  return `${own}${sector}.${limit}`;
}

/** Todo lo de la ficha en una lectura, y la conclusión del usuario. La app no concluye por él. */
export default function Decision({ data }) {
  const { ticker, price, decision } = data;
  const [notes, setNotes] = useState(decision.notes);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState(null);
  const currency = price?.currency;
  const business = businessText(data.financials);
  const rows = [
    ["Valor estimado", valueText(decision.value, currency)],
    ["Frente a parecidas", peersText(data.multiples, data.comparables)],
    business && ["Negocio", business],
    ["Tendencia", trendText(decision.trend)],
    ["En tu cartera", placeText(decision.place, ticker)],
  ].filter(Boolean);

  async function save(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const f = new FormData(form);
    setBusy(true); setMessage(null);
    try {
      const made = await api("/api/v1/research/decisions", { method: "POST", body: { instrument: data.instrument_id, conclusion: f.get("conclusion"), note: f.get("note"), review_months: f.get("review_months") } });
      setNotes((old) => [made, ...old]);
      form.reset();
      setMessage({ ok: made.review_on ? `Guardada. Te la recordará el ${fmtDay(made.review_on)} en «Qué revisar hoy».` : "Guardada." });
    } catch (e) { setMessage({ error: e.message }); }
    finally { setBusy(false); }
  }

  return <section className="card decision" aria-labelledby="sheet-decision">
    <h2 id="sheet-decision">Resumen para decidir</h2>
    <dl>{rows.map(([label, text]) => <div key={label}><dt>{label}</dt><dd>{text}</dd></div>)}</dl>
    <p className="muted small">Reúne lo que ya está en esta ficha; no califica ni recomienda. No hacer nada también es una decisión. <Link href={`/inteligencia?tab=trade&ticker=${encodeURIComponent(ticker)}`}>Simular una compra o venta</Link></p>
    <h3 id="sheet-conclusion">Tu conclusión</h3>
    <form onSubmit={save} aria-labelledby="sheet-conclusion">
      <label className="field"><span>Qué harás</span>
        <select name="conclusion" required defaultValue=""><option value="" disabled>Elige una</option>{Object.entries(CONCLUSIONS).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label>
      <label className="field"><span>Volver a verla</span>
        <select name="review_months" defaultValue=""><option value="">Sin fecha</option>{[1, 3, 6, 12].map((m) => <option key={m} value={m}>En {plural(m, "mes", "meses")}</option>)}</select></label>
      <label className="field decision-why"><span>Por qué</span><textarea name="note" required rows={2} maxLength={1000} placeholder="Qué viste y qué te haría cambiar de opinión" /></label>
      <button type="submit" disabled={busy}>{busy ? "Guardando…" : "Guardar conclusión"}</button>
    </form>
    {message?.error && <p role="alert" className="error">{message.error}</p>}
    {message?.ok && <p role="status">{message.ok}</p>}
    {notes.length > 0 && <ul className="decision-notes">{notes.map((n) => <li key={n.id}>
      <p><strong>{CONCLUSIONS[n.conclusion]}</strong> <span className="muted small">{fmtDate(n.created_at)}{n.price != null && ` · a ${fmtMoney(n.price, n.currency)}`}{n.change != null && ` · ${signed(n.change)} desde entonces`}{n.review_on && ` · volver a verla el ${fmtDay(n.review_on)}`}</span></p>
      <p>{n.note}</p>
    </li>)}</ul>}
    <p className="muted small">Cada conclusión guarda el precio de ese día y no se edita ni se borra: si cambias de opinión, guarda otra.</p>
  </section>;
}
