"use client";

import Link from "next/link";
import { fmtAmount, fmtGain, fmtQty, plural, signClass } from "../lib/api";
import Value from "../lib/Value";

const gain = (value) => (value == null ? "No evaluable" : fmtGain(value, "MXN"));

function Figure({ label, value, sub }) {
  return <div className="portfolio-figure"><dt>{label}</dt><dd className={signClass(value)}>{value == null ? "No evaluable" : <Value>{gain(value)}</Value>}</dd>{sub && <dd className="portfolio-figure-sub">{sub}</dd>}</div>;
}

function taxText(plan) {
  const change = Number(plan.tax_change_mxn);
  if (change === 0) return "No cambiaría el impuesto de referencia de este año.";
  return `Con la tasa de referencia del 10 %, serían unos ${fmtAmount(Math.abs(change), "MXN")} MXN ${change < 0 ? "menos" : "más"} de impuesto este año.`;
}

/** Cómo quedaría el resultado fiscal del año con unas ventas hipotéticas (`portfolio/sale_plan.py`). */
export default function TaxEffect({ plan, linked = true }) {
  const missing = plan.rows.filter((r) => r.reason), capped = plan.rows.filter((r) => r.capped), estimated = plan.rows.filter((r) => r.estimated);
  const apart = plan.rows.filter((r) => r.fund), after = Number(plan.after_mxn);
  return <section className="card tax-effect" aria-labelledby="tax-effect-title">
    <h3 id="tax-effect-title">En tu resultado fiscal de {plan.year}</h3>
    <dl>
      <Figure label="Resultado de estas ventas" value={plan.shares_mxn} sub={`MXN, ya con ${fmtAmount(plan.fee_mxn, "MXN")} de comisión estimada`} />
      <Figure label="Tu año, antes" value={plan.before_mxn} sub="MXN en ventas de acciones" />
      <Figure label="Tu año, después" value={plan.after_mxn} sub={plan.after_mxn != null && after < 0 ? "MXN: esa pérdida puede restarse en los diez años siguientes" : "MXN en ventas de acciones"} />
    </dl>
    {plan.tax_change_mxn != null && <p>{taxText(plan)} No descuenta pérdidas de años anteriores.{Number(plan.shares_mxn) < 0 && " Si vuelves a comprar, tu nuevo costo será más bajo y buena parte del ahorro solo se aplaza."}</p>}
    {plan.rows.length > 1 && <div className="data-table"><div className="tablewrap"><table>
      <caption className="sr">Resultado de cada venta hipotética</caption>
      <thead><tr><th scope="col">Emisora</th><th scope="col" className="num">Títulos</th><th scope="col" className="num">Resultado</th></tr></thead>
      <tbody>{plan.rows.map((r) => <tr key={r.ticker}>
        <th scope="row">{r.ticker}{r.fund && <small className="src">Aparte</small>}</th><td className="num">{fmtQty(r.quantity)}</td>
        <td className={`num ${signClass(r.result_mxn)}`}>{r.result_mxn == null ? "—" : <Value>{gain(r.result_mxn)}</Value>}</td>
      </tr>)}</tbody>
    </table></div></div>}
    <p className="muted small">
      {missing.length > 0 && `Sin datos suficientes: ${missing.map((r) => `${r.ticker} (${r.reason})`).join(", ")}. `}
      {capped.length > 0 && `De ${capped.map((r) => r.ticker).join(", ")} se usan los títulos de tu libro, que son menos. `}
      {estimated.length > 0 && `${estimated.map((r) => r.ticker).join(", ")}: el costo incluye compras estimadas. `}
      {apart.length > 0 && `${apart.map((r) => r.ticker).join(", ")} ${apart.length === 1 ? "va" : "van"} aparte${plan.apart_mxn != null ? ` (${gain(plan.apart_mxn)})` : ""} y no ${apart.length === 1 ? "cambia" : "cambian"} el resultado de acciones. `}
      {plural(plan.rows.length, "venta supuesta", "ventas supuestas")} al último precio y al último dólar guardados. Es una referencia para tu contador, no tu impuesto{linked ? <>; el detalle está en <Link href="/ventas">Ventas por ejercicio</Link></> : ""}.
    </p>
  </section>;
}
