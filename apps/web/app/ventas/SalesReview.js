"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api, fmtAmount, fmtDay, fmtGain, fmtSigned, plural, signClass } from "../lib/api";
import Value from "../lib/Value";

function Figure({ label, value, sub, tone }) {
  return <div className="portfolio-figure"><dt>{label}</dt><dd className={tone}>{tone ? <Value>{value}</Value> : value}</dd>{sub && <dd className="portfolio-figure-sub">{sub}</dd>}</div>;
}

const averages = (side) => [
  side.average_pct != null && `${fmtSigned(side.average_pct, "%")} por venta`,
  side.average_days != null && `${plural(side.average_days, "día", "días")} con los títulos`,
].filter(Boolean).join("; ");

function Review({ currency, data: { summary: s, rows } }) {
  const { after } = s;
  const better = Number(after.difference) < 0; // hoy valdrían menos de lo que recibiste
  const same = Number(after.difference) === 0;
  return <>
    <dl>
      <Figure label="Ventas con ganancia" value={`${s.won.count} de ${s.count}`} sub={`en total, ${fmtGain(s.result, currency)} ${currency}`} />
      <Figure label="Ganancia promedio" value={fmtGain(s.won.average, currency)} tone={signClass(s.won.average)} sub={averages(s.won)} />
      <Figure label="Pérdida promedio" value={s.lost.count ? fmtGain(s.lost.average, currency) : "Sin pérdidas"} tone={signClass(s.lost.average)} sub={averages(s.lost)} />
    </dl>
    {after.count > 0 && <p>
      Después de vender, {plural(after.rose, "subió", "subieron")} y {plural(after.fell, "bajó", "bajaron")}.{" "}
      {same ? "Hoy esos títulos valdrían lo mismo que recibiste" : <>Hoy esos títulos valdrían <b>{fmtAmount(Math.abs(Number(after.difference)), currency)} {currency} {better ? "menos" : "más"}</b> de lo que recibiste</>}
      {after.count < s.count && `, contando ${after.count} de ${s.count} ventas`}.
    </p>}
    <details>
      <summary>Ver cada venta ({rows.length})</summary>
      <div className="data-table"><div className="tablewrap"><table>
        <caption className="sr">Tus ventas en {currency} y lo que valdrían hoy</caption>
        <thead><tr><th scope="col">Emisora</th><th scope="col" className="num col-wide">Días</th><th scope="col" className="num col-wide">Recibiste</th><th scope="col" className="num">Ganancia</th><th scope="col" className="num col-wide">Hoy valdrían</th><th scope="col" className="num">Desde que vendiste</th></tr></thead>
        <tbody>{rows.map((r) => <tr key={`${r.ticker}-${r.date}-${r.quantity}-${r.net}`}>
          <th scope="row"><Link href={`/accion/${encodeURIComponent(r.ticker)}`}>{r.ticker}</Link><small className="src">{fmtDay(r.date)}</small>{r.estimated && <small className="src">Estimada</small>}</th>
          <td className="num col-wide">{r.days ?? "—"}</td>
          <td className="num col-wide">{fmtAmount(r.net, currency)}</td>
          <td className={`num ${signClass(r.result)}`}><Value>{fmtGain(r.result, currency)}</Value><small className="sales-review-pct">{fmtSigned(r.result_pct, "%")}</small></td>
          <td className="num col-wide">{fmtAmount(r.today, currency)}</td>
          <td className="num nowrap">{fmtGain(r.after, currency)}</td>
        </tr>)}</tbody>
      </table></div></div>
    </details>
    <p className="muted small">
      {after.missing.length > 0 && `Sin cierres para comparar con hoy: ${after.missing.join(", ")}. `}
      {s.estimated > 0 && `${plural(s.estimated, "venta usa", "ventas usan")} compras o precios estimados. `}
      {after.date && `Valor de hoy con cierres guardados; el más antiguo es del ${fmtDay(after.date)}. `}
      No incluye los dividendos que habrías cobrado ni lo que hiciste después con el dinero.
    </p>
  </>;
}

/** Qué dicen en conjunto todas las ventas del libro. No depende del ejercicio ni de la cuenta elegidos. */
export default function SalesReview({ revision }) {
  const [found, setFound] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let alive = true;
    api("/api/v1/portfolio/sales-review")
      .then((d) => { if (alive) { setFound(d.by_currency); setError(""); } })
      .catch((e) => { if (alive) setError(e.message); });
    return () => { alive = false; };
  }, [revision]);
  if (error && !found) return <p className="notice warn" role="status">No se pudo cargar cómo te ha ido al vender: {error}</p>;
  const currencies = Object.keys(found ?? {}).sort();
  if (!currencies.length) return null;
  return <section className="card stock-results sales-review" aria-labelledby="sales-review-title">
    <div>
      <h2 id="sales-review-title">Cómo te ha ido al vender</h2>
      <p className="muted small">Todas tus ventas, de todos los años y cuentas, con comisiones. Lo vendido de una emisora en un día cuenta como una venta. Lo que pierde y sigues teniendo no aparece aquí: por eso los aciertos pueden verse mejor de lo que son.</p>
    </div>
    {currencies.map((currency) => <Review key={currency} currency={currency} data={found[currency]} />)}
  </section>;
}
