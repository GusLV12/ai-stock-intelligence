"use client";

import { useEffect, useState } from "react";
import { api, basisLabel, fmtDay, fmtMoney, fmtNumber, providerLabel } from "../lib/api";
import Statements from "../lib/Statements";

const COLUMNS = [["pe", "P/E"], ["ps", "P/S"], ["p_fcf", "P/FCF"], ["p_b", "P/B"], ["ev_ebitda", "EV/EBITDA"], ["net_margin", "Margen neto %"], ["roe", "ROE %"], ["net_debt_ebitda", "Deuda neta/EBITDA"]];

/** Múltiplos de tus acciones con lo más reciente que informaron y el último precio guardado. */
export default function Multiples() {
  const [rows, setRows] = useState(null);
  const [error, setError] = useState("");
  const [revision, setRevision] = useState(0);

  useEffect(() => {
    let alive = true;
    api("/api/v1/fundamentals/multiples")
      .then((data) => { if (alive) { setRows(data); setError(""); } })
      .catch((e) => { if (alive) setError(e.message); });
    return () => { alive = false; };
  }, [revision]);

  if (!rows?.length) return error ? <p className="notice warn" role="status">No se pudieron calcular los múltiplos: {error}</p> : null;
  const ready = rows.filter((r) => !r.reason);
  const missing = rows.filter((r) => r.reason);
  return (
    <section className="card multiples" aria-labelledby="multiples-title">
      <div className="multiples-head">
        <div>
          <h2 id="multiples-title">Múltiplos de tus acciones</h2>
          <p className="muted small">Últimos 12 meses, o el último año fiscal si no se conocen, y último precio guardado. Un múltiplo alto o bajo no dice por sí solo si está cara o barata.</p>
        </div>
        <Statements onUpdated={() => setRevision((x) => x + 1)} />
      </div>
      {error && <p className="notice warn" role="alert">{error}</p>}
      {ready.length > 0 && (
        <div className="tablewrap">
          <table>
            <caption className="sr">Múltiplos por emisora</caption>
            <thead><tr><th>Emisora</th><th className="num">Precio</th><th>Periodo</th>{COLUMNS.map(([k, label]) => <th key={k} className="num">{label}</th>)}</tr></thead>
            <tbody>{ready.map((r) => (
              <tr key={r.instrument_id}>
                <th scope="row">{r.ticker}</th>
                <td className="num" title={`${r.price_provider} · ${fmtDay(r.price_date)}`}>{fmtMoney(r.price, r.currency)}</td>
                <td title={providerLabel(r.recent.source)}>{basisLabel(r.recent)}{r.recent.basis === "YEAR" && r.stale && <span className="muted small"> · atrasado</span>}</td>
                {COLUMNS.map(([k]) => <td key={k} className="num">{r.recent[k] == null ? "—" : fmtNumber(r.recent[k])}</td>)}
              </tr>
            ))}</tbody>
          </table>
        </div>
      )}
      {ready.length > 0 && <p className="muted small">«—» significa que falta el dato o que la base es negativa. EV/EBITDA y deuda neta solo restan el efectivo, no las inversiones. Los estados vienen de {[...new Set(ready.map((r) => providerLabel(r.recent.source)))].join(", ")}.</p>}
      {ready.filter((r) => r.note).map((r) => <p key={r.instrument_id} className="muted small"><strong>{r.ticker}</strong>: {r.note}</p>)}
      {missing.length > 0 && (
        <details>
          <summary>{missing.length} {missing.length === 1 ? "emisora sin múltiplos" : "emisoras sin múltiplos"}</summary>
          <ul>{missing.map((r) => <li key={r.instrument_id}><strong>{r.ticker}</strong>: {r.reason}</li>)}</ul>
        </details>
      )}
    </section>
  );
}
