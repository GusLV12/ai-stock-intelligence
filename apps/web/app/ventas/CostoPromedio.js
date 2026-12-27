"use client";

import { useEffect, useState } from "react";
import { api, fmtAmount, fmtDay, fmtMoney, fmtQty, signClass } from "../lib/api";
import Loading from "../lib/Loading";

const mxn = (value) => (value == null ? "—" : fmtMoney(value, "MXN"));
const saleDay = (iso) => new Date(iso).toLocaleDateString("sv-SE", { timeZone: "America/Mexico_City" });

/** Referencia para el contador: costo promedio por emisora, actualizado con el INPC. No toca el libro ni su FIFO. */
export default function CostoPromedio({ year, account }) {
  const url = `/api/v1/tax/years/${year}/average-cost${account ? `?account=${encodeURIComponent(account)}` : ""}`;
  const [state, setState] = useState({ url: null });
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  useEffect(() => {
    let alive = true;
    api(url).then((data) => { if (alive) setState({ url, data }); }).catch((error) => { if (alive) setState({ url, error: error.message }); });
    return () => { alive = false; };
  }, [url]);
  async function fetchMissing() {
    setBusy(true); setMessage("");
    try {
      const data = await api(url, { method: "POST" });
      setState({ url, data });
      if (data.reason) setMessage(data.reason);
    } catch (error) { setMessage(error.message); }
    setBusy(false);
  }
  const { data, error } = state.url === url ? state : {};
  const missing = data ? data.missing_fix.length + data.missing_inpc.length : 0;
  return <section className="card" aria-labelledby="average-cost-title">
    <div className="sales-section-head"><div><h2 id="average-cost-title">Costo promedio actualizado</h2>
      <p className="muted small">{data?.note ?? "Referencia para tu contador; no determina el impuesto."}</p></div>
      {missing > 0 && <button type="button" onClick={fetchMissing} disabled={busy}>{busy ? "Consultando Banxico…" : "Traer INPC y tipos de cambio"}</button>}</div>
    {error && <p className="error" role="alert">{error}</p>}
    {!data && !error && <Loading rows={[120]} />}
    {message && <p className="notice warn" role="status">{message}</p>}
    {data && !data.rows.length && <p className="muted">Sin ventas en este ejercicio.</p>}
    {data?.rows.length > 0 && <>
      {data.totals.incomplete_sales > 0 && <p className="muted small">Ventas sin datos suficientes: {data.totals.incomplete_sales}. Los totales incompletos no se muestran.</p>}
      <dl className="sales-breakdown">
        <div><dt>Ingreso neto de las ventas</dt><dd>{mxn(data.totals.proceeds_mxn)}</dd></div>
        <div><dt>Costo promedio</dt><dd>{mxn(data.totals.cost_mxn)}</dd></div>
        <div><dt>Costo promedio actualizado</dt><dd>{mxn(data.totals.updated_cost_mxn)}</dd></div>
        <div><dt>Resultado de referencia</dt><dd className={signClass(data.totals.result_mxn)}>{mxn(data.totals.result_mxn)}</dd></div>
        {data.totals.estimated_sales > 0 && <div><dt>· de ventas con datos estimados ({data.totals.estimated_sales})</dt><dd className={signClass(data.totals.result_estimated)}>{mxn(data.totals.result_estimated)}</dd></div>}
      </dl>
      <details><summary>Ver cada venta ({data.rows.length})</summary>
        <div className="tablewrap"><table><caption className="sr">Costo promedio actualizado de cada venta</caption>
          <thead><tr><th>Fecha</th><th>Emisora</th><th className="num">Títulos</th><th className="num">Ingreso neto</th><th className="num">Costo promedio</th><th className="num">Actualizado</th><th className="num">Resultado</th><th>Observaciones</th></tr></thead>
          <tbody>{data.rows.map((r) => <tr key={r.id}>
            <td>{fmtDay(saleDay(r.executed_at))}</td><td>{r.ticker || r.instrument}</td><td className="num">{fmtQty(r.quantity)}</td>
            <td className="num">{fmtAmount(r.proceeds_mxn, "MXN")}</td><td className="num">{fmtAmount(r.cost_mxn, "MXN")}</td><td className="num">{fmtAmount(r.updated_cost_mxn, "MXN")}</td>
            <td className={`num ${signClass(r.result_mxn)}`}>{fmtAmount(r.result_mxn, "MXN")}</td>
            <td>{[r.reason, r.estimated && "usa datos estimados", r.asset_class !== "STOCK" && !r.rule_confirmed && "confirmar si le aplica el art. 129", r.rule_confirmed && r.rule === "OTHER" && "la marcaste aparte"].filter(Boolean).join("; ") || "—"}</td>
          </tr>)}</tbody></table></div>
      </details>
    </>}
  </section>;
}
