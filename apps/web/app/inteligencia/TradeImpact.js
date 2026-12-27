"use client";

import Link from "next/link";
import { useState } from "react";
import { api, numText as num, plural, providerLabel } from "../lib/api";
import TaxEffect from "../ventas/TaxEffect";
import { ASSET_CLASSES, Notes, pct, Provenance, Stat, usd, useGuard } from "./shared";

const points = (before, after) => {
  if (before == null || after == null) return "—";
  const diff = (Number(after) - Number(before)) * 100;
  if (Math.abs(diff) < 0.05) return "sin cambio";
  return `${diff > 0 ? "+" : "−"}${Math.abs(diff).toFixed(1)} pp`;
};
const limitText = (b) => {
  const subject = b.type === "min_cash" ? "Efectivo mínimo" : b.type === "asset_class" ? ASSET_CLASSES[b.subject] ?? b.subject : b.subject;
  return `${subject}: ${Number(b.weight_pct).toFixed(1)}%, ${b.type === "min_cash" ? "mínimo" : "límite"} ${Number(b.limit_pct).toFixed(1)}%`;
};

/** Qué cambiaría en la cartera con una compra o venta hipotética. No registra nada. */
export default function TradeImpact({ ticker = "" }) {
  const guard = useGuard();
  const [state, setState] = useState({ status: "idle" });
  const [side, setSide] = useState("buy");

  async function run(e) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    const body = { ticker: f.get("ticker"), side, funding: f.get("funding"), [f.get("unit")]: num(f.get("quantity")) };
    setState({ status: "loading" });
    try {
      setState({ status: "ready", data: await api("/api/v1/portfolio/trade-impact", { method: "POST", body }) });
    } catch (err) {
      if (!guard(err)) setState({ status: "error", message: err.message });
    }
  }

  const d = state.status === "ready" ? state.data : null;
  const rows = d && [
    [`Peso de ${d.ticker}`, "position_weight"],
    [`Clase: ${ASSET_CLASSES[d.asset_class] ?? d.asset_class}`, "class_weight"],
    [`Sector: ${ASSET_CLASSES[d.industry] ?? d.industry}`, "sector_weight"],
    ["Efectivo", "cash_weight"],
    ["Las 5 mayores", "top5_weight"],
    ["Volatilidad anual", "volatility"],
  ];
  return (
    <div className="stack">
      <form className="card form" onSubmit={run}>
        <fieldset>
          <legend>Operación hipotética</legend>
          <label className="field"><span>Emisora</span><input name="ticker" defaultValue={ticker} required maxLength={20} autoCapitalize="characters" autoComplete="off" placeholder="NVDA" /></label>
          <label className="field"><span>Operación</span><select value={side} onChange={(e) => setSide(e.target.value)}><option value="buy">Comprar</option><option value="sell">Vender</option></select></label>
          <label className="field"><span>Cantidad</span><input name="quantity" required inputMode="decimal" autoComplete="off" placeholder="200" /></label>
          <label className="field"><span>En</span><select name="unit"><option value="amount">USD</option><option value="shares">Títulos</option></select></label>
          <label className="field"><span>{side === "buy" ? "Se paga" : "Lo vendido"}</span>
            <select name="funding" key={side} defaultValue={side === "buy" ? "external" : "cash"}><option value="external">{side === "buy" ? "Con una aportación nueva" : "Se retira de la cartera"}</option><option value="cash">{side === "buy" ? "Con el efectivo de la cartera" : "Queda como efectivo"}</option></select>
          </label>
        </fieldset>
        <button type="submit" disabled={state.status === "loading"}>{state.status === "loading" ? "Calculando…" : "Simular"}</button>
      </form>
      {state.status === "error" && <p role="alert" className="error">{state.message}</p>}
      {d && (
        <>
          <p className="notice warn" role="note">{d.disclaimer}</p>
          <div className="stats">
            <Stat label={d.side === "buy" ? "Compra" : "Venta"} value={usd(d.amount_usd)} sub={`${Number(d.shares).toLocaleString("es-MX", { maximumFractionDigits: 6 })} títulos de ${d.ticker}`} />
            <Stat label="Precio usado" value={usd(d.price)} sub={`${d.price_provider ? providerLabel(d.price_provider) : "sin fuente"}${d.price_age_hours != null ? ` · hace ${Number(d.price_age_hours).toFixed(1)} h` : ""}`} />
            <Stat label="Valor total después" value={usd(d.after.total_usd)} sub={d.before ? `antes ${usd(d.before.total_usd)}` : undefined} />
            <Stat label="Diversificación después" value={`${Number(d.after.effective_positions).toFixed(1)} posiciones`} sub={`${d.before ? `antes ${Number(d.before.effective_positions).toFixed(1)}; ` : ""}equivalentes de igual peso`} />
          </div>
          {d.new_breaches.length > 0 && <div className="notice warn" role="status"><strong>{plural(d.new_breaches.length, "límite de tu política se incumpliría", "límites de tu política se incumplirían")}</strong><ul>{d.new_breaches.map((b) => <li key={b.type + b.subject}>{limitText(b)}</li>)}</ul></div>}
          {d.solved_breaches.length > 0 && <p className="notice" role="status">Dejaría de incumplirse: {d.solved_breaches.map(limitText).join("; ")}.</p>}
          {!d.has_policy && <p className="muted small">Sin una política guardada no se comparan límites. Puedes definirla en Exposición.</p>}
          <section className="card intel-weight intel-impact" aria-labelledby="impact-title">
            <h3 id="impact-title">Antes y después</h3>
            <div className="tablewrap intel-issuer-table">
              <table>
                <caption className="sr">Cartera antes y después de la operación</caption>
                <thead><tr><th scope="col">Medida</th><th scope="col" className="num">Antes</th><th scope="col" className="num">Después</th><th scope="col" className="num">Cambio</th></tr></thead>
                <tbody>{rows.map(([label, key]) => <tr key={key}><th scope="row">{label}</th><td className="num">{pct(d.before?.[key])}</td><td className="num">{pct(d.after[key])}</td><td className="num">{points(d.before?.[key], d.after[key])}</td></tr>)}</tbody>
              </table>
            </div>
            <p className="muted small">pp: puntos porcentuales. Volatilidad histórica del último año, en las mismas fechas antes y después; no predice la futura. {d.ticker} se analiza en <Link href={`/tecnico?ticker=${encodeURIComponent(d.ticker)}`}>Técnico</Link>.</p>
          </section>
          {d.tax && <TaxEffect plan={d.tax} />}
          <Notes items={d.warnings} />
          <Provenance data={d} />
        </>
      )}
    </div>
  );
}
