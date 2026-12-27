"use client";

import { useEffect, useState } from "react";
import { api, fmtAmount, fmtDate, fmtGain, fmtMoney, plural, signClass } from "../lib/api";
import Value from "../lib/Value";

const URL = "/api/v1/tax/years";
const FIGURES = { shares_mxn: "acciones", funds_mxn: "ventas aparte", dividends_mxn: "dividendos" };
const mxn = (value) => (value == null ? "sin dato" : fmtMoney(value, "MXN"));
const list = new Intl.ListFormat("es-MX");

function Result({ value }) {
  return value == null ? "—" : <Value>{fmtGain(value, "MXN")}</Value>;
}

/** Todos los ejercicios, las pérdidas por restar y la marca de «declarado», que avisa si las cifras cambian después. */
export default function TaxYears({ revision }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  useEffect(() => {
    let alive = true;
    api(URL).then((d) => { if (alive) { setData(d); setError(""); } }).catch((e) => { if (alive) setError(e.message); });
    return () => { alive = false; };
  }, [revision]);
  async function mark(year, declared) {
    setBusy(true); setMessage("");
    try { setData(await api(`${URL}/${year}/declared`, { method: "POST", body: { declared } })); }
    catch (e) { setMessage(e.message); }
    setBusy(false);
  }
  if (error && !data) return <p className="notice warn" role="status">No se pudieron cargar tus ejercicios: {error}</p>;
  if (!data || !data.rows.length) return null;
  const { rows, left } = data;
  const missing = rows.filter((r) => Object.keys(FIGURES).some((key) => r[key] == null));
  const estimated = rows.filter((r) => r.estimated > 0);
  return <section className="card stock-results sales-review" aria-labelledby="tax-years-title">
    <div className="sales-section-head"><div>
      <h2 id="tax-years-title">Tus ejercicios</h2>
      <p className="muted small">Lo que ganaste o perdiste cada año, en pesos y con el costo promedio actualizado. Cuando presentes tu declaración anual, márcala aquí: si después cambia una cifra de ese año, la app te avisa. Es una referencia; no calcula tu impuesto ni sabe qué presentaste.</p>
    </div></div>
    {message && <p className="notice warn" role="status">{message}</p>}
    {rows.filter((r) => r.changes.length > 0).map((r) => <div className="notice warn tax-year-change" role="note" key={r.year}>
      <p>{r.year} cambió desde que lo marcaste el {fmtDate(r.declared_at)}: {list.format(r.changes.map((c) => `${FIGURES[c.figure]}, de ${mxn(c.was)} a ${mxn(c.now)}`))}. Revisa con tu contador si hace falta corregir la declaración.</p>
      <button type="button" className="ghost" disabled={busy || r.changes.some((c) => c.now == null)} onClick={() => mark(r.year, true)}>Guardar las cifras nuevas</button>
    </div>)}
    <div className="data-table"><div className="tablewrap"><table>
      <caption className="sr">Resultado de cada ejercicio, en pesos</caption>
      <thead><tr><th scope="col">Ejercicio</th><th scope="col" className="num">Resultado</th><th scope="col" className="num col-wide">Dividendos menos retención</th><th scope="col" className="num">Declarado</th></tr></thead>
      <tbody>{rows.toReversed().map((r) => <tr key={r.year}>
        <th scope="row">{r.year}<small className="src">{r.current && "En curso"}</small></th>
        <td className={`num ${signClass(r.shares_mxn)}`}><Result value={r.shares_mxn} /><small className="src">{plural(r.shares, "venta de acciones", "ventas de acciones")}</small>{Number(r.used_mxn) > 0 && <small className="src">{fmtAmount(r.after_mxn, "MXN")} al restar pérdidas anteriores</small>}{r.funds > 0 && <small className="src">Aparte: <span className="nowrap">{r.funds_mxn == null ? "—" : fmtGain(r.funds_mxn, "MXN")}</span></small>}</td>
        <td className="num col-wide">{fmtAmount(r.dividends_mxn, "MXN")}</td>
        <td className="num">{r.current ? "—" : r.declared_at
          ? <>Sí<small className="src">{fmtDate(r.declared_at)}</small><button type="button" className="ghost" disabled={busy} aria-label={`Quitar la marca de ${r.year}`} onClick={() => mark(r.year, false)}>Quitar</button></>
          : <button type="button" className="ghost" disabled={busy} aria-label={`Marcar ${r.year} como declarado`} onClick={() => mark(r.year, true)}>Marcar</button>}</td>
      </tr>)}</tbody>
    </table></div></div>
    <p>{left == null ? "No se puede saber qué pérdidas te quedan por restar: falta el dato de algún año."
      : left.length === 0 ? "No te quedan pérdidas de acciones por restar."
      : `Pérdidas de acciones por restar: ${list.format(left.map((l) => `${fmtMoney(l.mxn, "MXN")} de ${l.year}, hasta ${l.until}`))}.`}</p>
    <p className="muted small">
      {missing.length > 0 && `Falta un tipo de cambio o INPC en ${list.format(missing.map((r) => String(r.year)))}: elige ese ejercicio más abajo y tráelo. `}
      {estimated.length > 0 && `Con compras o ventas estimadas: ${list.format(estimated.map((r) => String(r.year)))}. `}
      Una pérdida de acciones se resta de las ganancias de los diez años siguientes, primero la más vieja; aquí va sin actualizar por inflación, así que la cifra real puede ser algo mayor. Lo que va aparte no suma ni resta con tus acciones; lo eliges en «Qué regla sigue cada emisora».
    </p>
  </section>;
}
