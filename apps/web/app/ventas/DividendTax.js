"use client";

import { useEffect, useState } from "react";
import { api, fmtAmount, fmtDay, fmtMoney } from "../lib/api";
import Value from "../lib/Value";

const URL = "/api/v1/tax/dividends";
const mxn = (value) => (value == null ? "No evaluable" : fmtMoney(value, "MXN"));
const monthName = (iso) => new Date(`${iso.slice(0, 10)}T12:00:00`).toLocaleDateString("es-MX", { month: "long", year: "numeric" });

function Figure({ label, value, sub }) {
  return <div className="portfolio-figure"><dt>{label}</dt><dd><Value>{value}</Value></dd>{sub && <dd className="portfolio-figure-sub">{sub}</dd>}</div>;
}

/** El 10 % adicional de los dividendos extranjeros, por mes de cobro. La app no sabe si ya se pagó. */
export default function DividendTax({ revision }) {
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
  if (error && !data) return <p className="notice warn" role="status">No se pudo cargar el 10 % de tus dividendos: {error}</p>;
  if (!data || !data.rows.length) return null;
  const { rows, year, next, funds } = data;
  return <section className="card stock-results sales-review" aria-labelledby="dividend-tax-title">
    <div className="sales-section-head"><div>
      <h2 id="dividend-tax-title">El 10 % de tus dividendos</h2>
      <p className="muted small">Los dividendos de empresas extranjeras pagan en México un 10 % adicional, a más tardar el día 17 del mes siguiente al cobro (artículo 142, fracción V, de la LISR). Es una referencia para tu contador: la app no sabe si ya lo pagaste.</p>
    </div>{data.missing_fix.length > 0 && <button type="button" onClick={fetchMissing} disabled={busy}>{busy ? "Consultando Banxico…" : "Traer tipos de cambio"}</button>}</div>
    {message && <p className="notice warn" role="status">{message}</p>}
    <dl>
      <Figure label={`Por lo cobrado en ${year}`} value={mxn(data.current_mxn)} sub="Sin recargos" />
      {rows.some((r) => r.year < year) && <Figure label="Por años anteriores" value={mxn(data.before_mxn)} sub="Sin recargos ni actualización" />}
      <Figure label="Siguiente fecha límite" value={next ? fmtDay(next.due) : "Ninguna"}
        sub={next ? `${mxn(next.tax_mxn)} por ${monthName(next.month)}` : "Las de tu libro ya pasaron; lo más reciente llega con tu próximo estado de cuenta"} />
    </dl>
    <details>
      <summary>Ver cada mes ({rows.length})</summary>
      <div className="data-table"><div className="tablewrap"><table>
        <caption className="sr">10 % adicional por mes de cobro, en pesos</caption>
        <thead><tr><th scope="col">Mes de cobro</th><th scope="col" className="num col-wide">Cobrado menos retención</th><th scope="col" className="num">10 %</th><th scope="col" className="num">Fecha límite</th></tr></thead>
        <tbody>{rows.toReversed().map((r) => <tr key={r.month}>
          <th scope="row">{monthName(r.month)}<small className="src">{r.tickers.join(", ")}</small></th>
          <td className="num col-wide">{fmtAmount(r.net_mxn, "MXN")}</td>
          <td className="num">{r.tax_mxn == null ? <>—<small className="src">Falta el tipo de cambio</small></> : fmtAmount(r.tax_mxn, "MXN")}</td>
          <td className="num">{fmtDay(r.due)}</td>
        </tr>)}</tbody>
      </table></div></div>
    </details>
    <p className="muted small">
      Según lo cobrado en tu libro, menos la retención del otro país, con el dólar publicado en el DOF el día anterior. Además, estos dividendos se suman en tu declaración anual, donde la retención puede acreditarse con un límite.
      {funds.length > 0 && ` Incluye lo que repartieron fondos (${funds.join(", ")}): confirma con tu contador si les aplica.`}
    </p>
  </section>;
}
