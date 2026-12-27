"use client";

import { useState } from "react";
import { api, fmtQty, numText } from "../lib/api";
import TaxEffect from "./TaxEffect";

/** Probar ventas antes de cerrar el año. El usuario elige qué y cuánto; no se guarda ni se envía ninguna orden. */
export default function SalePlan({ rows }) {
  const [picked, setPicked] = useState({});
  const [plan, setPlan] = useState(null);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  if (!rows.length) return null;
  const change = (id, value) => { setPicked((p) => ({ ...p, [id]: value })); setPlan(null); };
  async function run(e) {
    e.preventDefault();
    const sales = rows.filter((r) => picked[r.instrument]?.trim()).map((r) => ({ instrument: r.instrument, quantity: numText(picked[r.instrument]) }));
    setMessage(""); setPlan(null);
    if (!sales.length) { setMessage("Escribe cuántos títulos venderías de al menos una emisora."); return; }
    setBusy(true);
    try { setPlan(await api("/api/v1/tax/sale-plan", { method: "POST", body: { sales } })); }
    catch (err) { setMessage(err.message); }
    setBusy(false);
  }
  return <details className="sale-plan">
    <summary>Probar una venta</summary>
    <form onSubmit={run}>
      <p className="muted small">Escribe cuántos títulos venderías y verás cómo quedaría tu año. No guarda nada ni envía órdenes.</p>
      <div className="data-table tax-rules"><div className="tablewrap"><table>
        <caption className="sr">Títulos que venderías de cada emisora</caption>
        <thead><tr><th scope="col">Emisora</th><th scope="col">Títulos a vender</th></tr></thead>
        <tbody>{rows.map((r) => <tr key={r.instrument}>
          <th scope="row">{r.ticker}<small className="src">Tienes {fmtQty(r.quantity)}</small></th>
          <td><div className="sale-plan-pick">
            <input aria-label={`Títulos de ${r.ticker} a vender`} value={picked[r.instrument] ?? ""} onChange={(e) => change(r.instrument, e.target.value)} inputMode="decimal" autoComplete="off" placeholder="0" />
            <button type="button" className="ghost" onClick={() => change(r.instrument, r.quantity)} aria-label={`Todos los títulos de ${r.ticker}`}>Todos</button>
          </div></td>
        </tr>)}</tbody>
      </table></div></div>
      <div className="row-actions">
        <button type="submit" disabled={busy}>{busy ? "Calculando…" : "Ver cómo quedaría"}</button>
        <button type="button" className="ghost" onClick={() => { setPicked({}); setPlan(null); setMessage(""); }}>Vaciar</button>
      </div>
      {message && <p className="notice warn" role="status">{message}</p>}
    </form>
    {plan && <TaxEffect plan={plan} linked={false} />}
  </details>;
}
