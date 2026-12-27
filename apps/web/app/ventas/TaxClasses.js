"use client";

import { useEffect, useState } from "react";
import { api, plural } from "../lib/api";

const URL = "/api/v1/tax/classes";
const KINDS = { STOCK: "Acción", ETF: "Fondo", ADR: "ADR", CRYPTO: "Cripto" };
const RULES = { SHARES: "como acción", OTHER: "aparte" };

function Table({ rows, busy, choose, caption }) {
  return <div className="data-table tax-rules"><div className="tablewrap"><table>
    <caption className="sr">{caption}</caption>
    <thead><tr><th scope="col">Emisora</th><th scope="col">Regla</th></tr></thead>
    <tbody>{rows.map((r) => <tr key={r.instrument}>
      <th scope="row">{r.ticker}<small className="src">{KINDS[r.asset_class] ?? r.asset_class}</small></th>
      <td><select aria-label={`Regla de ${r.ticker}`} value={r.rule_confirmed ? r.rule : "PENDING"} disabled={busy} onChange={(e) => choose(r, e.target.value)}>
        <option value="PENDING">Por confirmar (cuenta {RULES[r.default]})</option>
        <option value="SHARES">Como acción</option>
        <option value="OTHER">Aparte</option>
      </select></td>
    </tr>)}</tbody>
  </table></div></div>;
}

/** La regla que sigue cada emisora en las cifras fiscales. La elige el usuario con su contador; la app no la decide. */
export default function TaxClasses({ revision, onChange }) {
  const [rows, setRows] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  useEffect(() => {
    let alive = true;
    api(URL).then((d) => { if (alive) { setRows(d.rows); setError(""); } }).catch((e) => { if (alive) setError(e.message); });
    return () => { alive = false; };
  }, [revision]);
  async function choose(row, rule) {
    setBusy(true); setMessage("");
    try { setRows((await api(URL, { method: "POST", body: { instrument: row.instrument, rule } })).rows); onChange(); }
    catch (e) { setMessage(e.message); }
    setBusy(false);
  }
  if (error && !rows) return <p className="notice warn" role="status">No se pudo cargar la regla de cada emisora: {error}</p>;
  if (!rows?.length) return null;
  const doubtful = rows.filter((r) => !r.clear);
  const stocks = rows.filter((r) => r.clear);
  const pending = doubtful.filter((r) => !r.rule_confirmed);
  return <section className="card stock-results sales-review" aria-labelledby="tax-classes-title">
    <div className="sales-section-head"><div>
      <h2 id="tax-classes-title">Qué regla sigue cada emisora</h2>
      <p className="muted small">«Como acción» la suma con tus ventas de acciones (artículo 129 de la LISR) y deja restar sus pérdidas. «Aparte» la deja fuera. Pregúntale a tu contador y márcalo aquí: cambian tus cifras de cada año y su Excel, no tu libro.</p>
    </div></div>
    {message && <p className="notice warn" role="status">{message}</p>}
    {doubtful.length > 0 && <>
      <p>{pending.length === 0 ? "Ya marcaste todos tus fondos y ADR."
        : `${plural(pending.length, "fondo o ADR", "fondos y ADR")} por confirmar: ${pending.map((r) => r.ticker).join(", ")}.`}</p>
      <Table rows={doubtful} busy={busy} choose={choose} caption="Regla de fondos y ADR" />
    </>}
    {stocks.length > 0 && <details>
      <summary>Ver tus acciones ({stocks.length})</summary>
      <Table rows={stocks} busy={busy} choose={choose} caption="Regla de cada acción" />
      <p className="muted small">Se cuentan como acciones. Para que les toque esa regla deben estar en el listado del SIC, el mercado de valores extranjeros en México; confírmalo con tu contador.</p>
    </details>}
  </section>;
}
