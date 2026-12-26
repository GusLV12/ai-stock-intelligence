"use client";

import { useState } from "react";
import { api, fmtMoney, numText, plural } from "../lib/api";
import { ASSET_CLASSES, Provenance, Stat, usd, useGuard } from "./shared";

const MODES = {
  current: ["Como está hoy", "Cada una recibe según lo que pesa. Tus proporciones no cambian."],
  equal: ["Lo mismo a cada una", "Todas reciben la misma cantidad de dinero."],
  smallest: ["Primero las más pequeñas", "Compra las que menos valen hasta emparejarlas entre sí. No mira si son buenas o malas inversiones."],
};
const weight = (v) => `${Number(v).toFixed(1)}%`;
const shares = (v) => Number(v).toLocaleString("es-MX", { maximumFractionDigits: 6 });
const subject = (b) => ASSET_CLASSES[b.subject] ?? b.subject;

/** Cuánto tocaría a cada emisora de una aportación nueva. No registra ni ordena nada. */
export default function Contribution() {
  const guard = useGuard();
  const [mode, setMode] = useState("current");
  const [state, setState] = useState({ status: "idle" });

  async function run(e) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    const body = { amount: numText(f.get("amount")), currency: f.get("currency"), mode, tickers: String(f.get("tickers")).split(/[\s,;]+/).filter(Boolean) };
    setState({ status: "loading" });
    try {
      setState({ status: "ready", data: await api("/api/v1/portfolio/contribution-preview", { method: "POST", body }) });
    } catch (err) {
      if (!guard(err)) setState({ status: "error", message: err.message });
    }
  }

  const d = state.status === "ready" ? state.data : null;
  return <>
    <form className="card form" onSubmit={run} aria-labelledby="contribution-title">
      <h2 id="contribution-title">Repartir una aportación</h2>
      <p className="muted small">Escribe cuánto vas a meter y mira cuánto tocaría a cada acción que ya tienes. Solo calcula: no compra ni registra nada.</p>
      <fieldset>
        <legend className="sr">Datos de la aportación</legend>
        <label className="field"><span>Aportación</span><input name="amount" required inputMode="decimal" autoComplete="off" placeholder="3000" /></label>
        <label className="field"><span>Moneda</span><select name="currency"><option value="MXN">Pesos (MXN)</option><option value="USD">Dólares (USD)</option></select></label>
        <label className="field"><span>Cómo repartirla</span><select value={mode} onChange={(e) => setMode(e.target.value)} aria-describedby="contribution-mode">{Object.entries(MODES).map(([k, [label]]) => <option key={k} value={k}>{label}</option>)}</select></label>
        <label className="field"><span>Solo entre estas (opcional)</span><input name="tickers" autoCapitalize="characters" autoComplete="off" maxLength={400} placeholder="AAA, BBB" /></label>
      </fieldset>
      <p id="contribution-mode" className="muted small" aria-live="polite">{MODES[mode][1]}</p>
      <button type="submit" disabled={state.status === "loading"}>{state.status === "loading" ? "Calculando…" : "Repartir"}</button>
    </form>
    {state.status === "error" && <p role="alert" className="error">{state.message}</p>}
    {d && <section className="stack" aria-label="Reparto de la aportación">
      <p className="notice warn" role="note">{d.disclaimer}</p>
      <div className="stats">
        <Stat label="Aportación" value={usd(d.amount_usd)} sub={d.currency === "MXN" ? `${fmtMoney(d.amount, "MXN")} a ${Number(d.fx.rate).toFixed(4)}; tu broker puede cobrarte otro tipo de cambio` : undefined} />
        <Stat label="Se invertiría" value={usd(d.invested_usd)} sub={`en ${plural(d.rows.length, "emisora", "emisoras")}`} />
        <Stat label="Comisión estimada" value={usd(d.fees_usd)} sub={d.fee_year ? `${Number(d.fee_pct).toFixed(2)}%, lo que te han cobrado en ${d.fee_year}` : "sin comisiones registradas en tu libro"} />
      </div>
      {d.new_breaches.length > 0 && <div className="notice warn" role="status"><strong>{plural(d.new_breaches.length, "límite de tu política se incumpliría", "límites de tu política se incumplirían")}</strong><ul>{d.new_breaches.map((b) => <li key={b.type + b.subject}>{b.type === "min_cash" ? "Efectivo mínimo" : subject(b)}: {weight(b.weight_pct)}, límite {weight(b.limit_pct)}</li>)}</ul></div>}
      <div className="tablewrap"><table className="contribution-table">
        <caption className="sr">Cuánto tocaría a cada emisora</caption>
        <thead><tr><th scope="col">Emisora</th><th scope="col" className="num">Compra</th><th scope="col" className="num">Peso</th></tr></thead>
        <tbody>{d.rows.map((r) => <tr key={r.ticker}>
          <th scope="row">{r.ticker}</th>
          <td className="num">{usd(r.amount_usd)}<small className="src">{shares(r.shares)} títulos a {usd(r.price)}</small></td>
          <td className="num">{weight(r.weight_after_pct)}<small className="src">hoy {weight(r.weight_before_pct)}</small></td>
        </tr>)}</tbody>
      </table></div>
      {d.untouched > 0 && <p className="muted small">{plural(d.untouched, "emisora no recibe", "emisoras no reciben")} nada con este reparto.</p>}
      {d.excluded.length > 0 && <p className="notice warn">Sin un precio en USD, quedan fuera: {d.excluded.join(", ")}.</p>}
      {!d.has_policy && <p className="muted small">Sin una política guardada no se comparan límites. Puedes definirla en Exposición.</p>}
      <Provenance data={d} />
    </section>}
  </>;
}
