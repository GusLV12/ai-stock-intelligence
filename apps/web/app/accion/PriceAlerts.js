"use client";

import Link from "next/link";
import { useState } from "react";
import { api, fmtAmount, fmtDay, fmtSigned, numText } from "../lib/api";
import Icon from "../lib/Icon";

const STEPS = [-10, -5, 5, 10];
const side = (kind) => (kind === "PRICE_ABOVE" ? "suba a" : "baje a");

/** Alertas de precio de esta emisora. El sentido (sube o baja) sale de comparar con el último precio guardado. */
export default function PriceAlerts({ ticker, instrumentId, price, breakEven, initial }) {
  const [alerts, setAlerts] = useState(initial);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState(null);
  const now = Number(price?.value);
  const target = Number(numText(text));
  const valid = target > 0 && Number.isFinite(target) && target !== now;
  const kind = target > now ? "PRICE_ABOVE" : "PRICE_BELOW";
  const repeated = valid && alerts.some((a) => a.kind === kind && Number(a.current_threshold) === target);
  const money = (v) => fmtAmount(v, price.currency);

  async function run(work) {
    setBusy(true); setMessage(null);
    try { await work(); }
    catch (e) { setMessage({ error: e.message }); }
    finally { setBusy(false); }
  }
  function create(event) {
    event.preventDefault();
    if (!valid || repeated) return;
    run(async () => {
      const made = await api("/api/v1/technical/alerts", { method: "POST", body: { ticker, instrument_id: instrumentId, kind, threshold: numText(text) } });
      setAlerts((old) => [made, ...old]);
      setText("");
      setMessage({ ok: made.met ? "Alerta creada. Ya se cumple con el último precio guardado." : "Alerta creada." });
    });
  }
  const remove = (alert) => run(async () => {
    await api(`/api/v1/technical/alerts/${alert.id}/cancel`, { method: "POST", body: {} });
    setAlerts((old) => old.filter((a) => a.id !== alert.id));
  });

  return <section className="card price-alerts" aria-labelledby="sheet-alerts">
    <h2 id="sheet-alerts">Avísame a un precio</h2>
    {!price ? <p className="muted">Hace falta un precio guardado para poner una alerta.</p> : <form onSubmit={create}>
      <label htmlFor="alert-price">Precio en {price.currency}</label>
      <input id="alert-price" inputMode="decimal" autoComplete="off" maxLength={14} required value={text} onChange={(e) => setText(e.target.value)} aria-describedby="alert-help" />
      <button type="submit" disabled={busy || !valid || repeated}>Avisarme</button>
      <div className="row-actions" role="group" aria-label="Precios rápidos">
        {STEPS.map((step) => <button key={step} type="button" className="ghost" onClick={() => setText((now * (1 + step / 100)).toFixed(2))}>{step > 0 ? "+" : "−"}{Math.abs(step)} %</button>)}
        {breakEven != null && <button type="button" className="ghost" onClick={() => setText(Number(breakEven).toFixed(2))}>Recuperar mi costo</button>}
      </div>
      <p id="alert-help" className="muted small" aria-live="polite">
        {repeated ? "Ya tienes esa alerta."
          : valid ? `Te avisará cuando ${side(kind)} ${money(target)}: ${fmtSigned(((target / now - 1) * 100).toFixed(2), "%")} desde ${money(price.value)}, el precio del ${fmtDay(price.date)}.`
            : `El último precio guardado es ${money(price.value)}, del ${fmtDay(price.date)}.`}
      </p>
    </form>}
    {message?.error && <p role="alert" className="error">{message.error}</p>}
    {message?.ok && <p role="status">{message.ok}</p>}
    {alerts.length > 0 && <ul className="price-alert-list">{alerts.map((a) => <li key={a.id}>
      <span>{a.threshold == null ? "Por una señal técnica" : `Cuando ${side(a.kind)} ${fmtAmount(a.current_threshold, a.currency)}`}{a.note && <small className="src">{a.note}</small>}</span>
      <button type="button" className="ghost symbol-star" disabled={busy} title="Quitar alerta" aria-label={a.threshold == null ? "Quitar la alerta por señal" : `Quitar la alerta de ${fmtAmount(a.current_threshold, a.currency)}`} onClick={() => remove(a)}><Icon name="close" /></button>
    </li>)}</ul>}
    <p className="muted small">Avisa una sola vez, en «Qué revisar hoy» al abrir Portafolio; no envía correos ni mensajes. Usa los precios que guarda la app, no los del momento: si el precio llega y se regresa entre dos actualizaciones, no se entera. <Link href="/tecnico?tab=alerts">Ver todas tus alertas</Link></p>
  </section>;
}
