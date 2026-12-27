"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api, fmtAmount, fmtDate, fmtDateTime, fmtGain, plural, providerLabel, signClass } from "../lib/api";
import Value from "../lib/Value";
import SalePlan from "./SalePlan";

const URL = "/api/v1/tax/year-end";
const gain = (value) => (value == null ? "No evaluable" : fmtGain(value, "MXN"));

function Figure({ label, value, sub }) {
  return <div className="portfolio-figure"><dt>{label}</dt><dd className={signClass(value)}>{value == null ? "No evaluable" : <Value>{gain(value)}</Value>}</dd>{sub && <dd className="portfolio-figure-sub">{sub}</dd>}</div>;
}

/** Solo el año en curso: lo ganado en ventas y lo que resultaría de vender hoy cada posición. No dice qué vender. */
export default function YearEnd({ revision }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  useEffect(() => {
    let alive = true;
    api(URL).then((d) => { if (alive) { setData(d); setError(""); } }).catch((e) => { if (alive) setError(e.message); });
    return () => { alive = false; };
  }, [revision]);
  async function fetchMissing() {
    setBusy(true); setMessage("");
    try { const next = await api(URL, { method: "POST" }); setData(next); if (next.reason) setMessage(next.reason); }
    catch (e) { setMessage(e.message); }
    setBusy(false);
  }
  if (error && !data) return <p className="notice warn" role="status">No se pudo cargar el cierre del año: {error}</p>;
  if (!data || !data.rows.length) return null;
  const { sold, losing, rows, year, fx } = data;
  const missing = data.missing_fix.length + data.missing_inpc.length;
  const unknown = rows.filter((r) => r.reason);
  const after = Number(losing.after_mxn);
  return <section className="card stock-results sales-review" aria-labelledby="year-end-title">
    <div className="sales-section-head"><div>
      <h2 id="year-end-title">Antes de cerrar {year}</h2>
      <p className="muted small">Las pérdidas de acciones que vendas antes de que acabe el año podrían restarse de lo que ganaste con otras. Aquí ves las dos cifras en pesos, con el costo promedio actualizado. No calcula tu impuesto ni dice qué conviene vender.</p>
    </div>{missing > 0 && <button type="button" onClick={fetchMissing} disabled={busy}>{busy ? "Consultando Banxico…" : "Traer INPC y tipos de cambio"}</button>}</div>
    {message && <p className="notice warn" role="status">{message}</p>}
    <dl>
      <Figure label={`Ya ganaste o perdiste en ${year}`} value={sold.shares_mxn}
        sub={`MXN, en ${plural(sold.shares, "venta de acciones", "ventas de acciones")}${sold.funds ? `; aparte, ${gain(sold.funds_mxn)} en ${plural(sold.funds, "venta que no cuenta como acción", "ventas que no cuentan como acciones")}` : ""}`} />
      <Figure label="Pérdidas sin vender" value={losing.losses_mxn}
        sub={losing.count == null ? "Falta un dato de alguna acción" : `MXN, en ${plural(losing.count, "acción que hoy vale", "acciones que hoy valen")} menos que su costo`} />
      {losing.count > 0 && <Figure label="Si las vendieras todas hoy" value={losing.after_mxn}
        sub={losing.after_mxn == null ? null : after < 0 ? "MXN: la pérdida que sobra puede restarse en los diez años siguientes" : "MXN de ganancia que quedaría en el año"} />}
    </dl>
    {losing.count > 0 && Number(sold.shares_mxn) > 0 && <p>Si te aplica la tasa del 10 %, cada $1,000 de pérdida que restes son unos $100 menos de impuesto. Si vuelves a comprar la acción, tu nuevo costo será más bajo y pagarás más cuando la vendas con ganancia: buena parte del ahorro solo se aplaza. Resta también las comisiones.</p>}
    <SalePlan key={revision} rows={rows.filter((r) => !r.reason)} />
    <details>
      <summary>Ver cada posición ({rows.length})</summary>
      <div className="data-table"><div className="tablewrap"><table>
        <caption className="sr">Resultado en pesos si vendieras hoy cada posición</caption>
        <thead><tr><th scope="col">Emisora</th><th scope="col" className="num col-wide">Vale hoy</th><th scope="col" className="num col-wide">Costo actualizado</th><th scope="col" className="num">Si vendieras hoy</th></tr></thead>
        <tbody>{rows.map((r) => <tr key={r.ticker}>
          <th scope="row"><Link href={`/accion/${encodeURIComponent(r.ticker)}`}>{r.ticker}</Link>{r.fund && <small className="src">Aparte</small>}{r.estimated && <small className="src">Estimada</small>}</th>
          <td className="num col-wide">{fmtAmount(r.value_mxn, "MXN")}</td>
          <td className="num col-wide">{fmtAmount(r.updated_cost_mxn, "MXN")}</td>
          <td className={`num ${signClass(r.result_mxn)}`}>{r.result_mxn == null ? <>—<small className="src">{r.reason}</small></> : <Value>{gain(r.result_mxn)}</Value>}</td>
        </tr>)}</tbody>
      </table></div></div>
    </details>
    <p className="muted small">
      {unknown.length > 0 && `Sin datos suficientes: ${unknown.map((r) => r.ticker).join(", ")}. `}
      {losing.estimated.length > 0 && `${losing.estimated.join(", ")}: el costo incluye compras estimadas y puede cambiar con el estado de cuenta. `}
      {data.price_at && `Precio más antiguo: ${fmtDateTime(data.price_at)} · `}
      {fx && `Dólar de hoy: ${Number(fx.rate).toFixed(4)} (${providerLabel(fx.provider)}, ${fmtDate(fx.observed_at)}). `}
      Según tu libro. Solo «Probar una venta» resta la comisión.
    </p>
    <p className="muted small">Según el artículo 129 de la LISR, las pérdidas se restan de ganancias del mismo tipo, de este año o de los diez siguientes; si pudiste restarlas en un año y no lo hiciste, pierdes ese derecho. La ley no fija un plazo para volver a comprar. Confirma con tu contador si cuenta el día de la orden o el de la liquidación.</p>
  </section>;
}
