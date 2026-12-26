"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api, fmtAmount, fmtDay, fmtSigned, providerLabel } from "./lib/api";

const NEAR = 5; // % debajo del máximo para decir que está cerca

/** Lugar del precio entre el mínimo (izquierda) y el máximo (derecha). Las cifras van siempre en texto al lado. */
export function RangeBar({ place }) {
  if (place == null) return null;
  return <span className="range-bar" aria-hidden="true"><span style={{ left: `${place}%` }} /></span>;
}

/** Dónde queda el precio de recuperación respecto al de hoy, dicho con palabras. */
export function recoverText(row) {
  const pct = Number(row.to_break_even_pct);
  if (pct === 0) return "está en tu costo";
  return pct > 0 ? `tiene que subir ${pct.toFixed(2)}%` : `${Math.abs(pct).toFixed(2)}% debajo del precio actual`;
}

export const feeText = (row) => Number(row.fee_pct) > 0
  ? `con ${row.fee_pct}% de comisión al vender, lo que te han cobrado en ${row.fee_year}`
  : "sin comisión al vender, porque tu libro no registra ninguna reciente";

const names = (rows) => rows.map((r) => r.ticker).join(", ");

/** Rango de 52 semanas y precio en que se recupera el costo de cada posición. `version` cambia con los precios. */
export default function PriceRange({ currency, version }) {
  const [state, setState] = useState({});
  useEffect(() => {
    let alive = true;
    api("/api/v1/portfolio/price-range")
      .then((d) => { if (alive) setState({ rows: d.rows }); })
      .catch((e) => { if (alive) setState((old) => ({ ...old, error: e.message })); });
    return () => { alive = false; };
  }, [version]);

  if (state.error && !state.rows) return <p className="notice warn" role="status">No se pudo cargar dónde está el precio de cada acción: {state.error}</p>;
  const rows = (state.rows ?? []).filter((r) => r.currency === currency);
  if (!rows.length) return null;
  const ranged = rows.filter((r) => !r.reason).sort((a, b) => Number(a.from_high_pct) - Number(b.from_high_pct));
  const rest = rows.filter((r) => r.reason);
  const costed = rows.filter((r) => r.break_even != null);
  const below = costed.filter((r) => Number(r.to_break_even_pct) > 0).sort((a, b) => Number(b.to_break_even_pct) - Number(a.to_break_even_pct));
  const near = ranged.filter((r) => Number(r.from_high_pct) >= -NEAR);
  const partial = ranged.filter((r) => !r.complete);
  const providers = [...new Set(ranged.map((r) => providerLabel(r.provider)))];
  return (
    <section className="card price-range" aria-labelledby="price-range-title">
      <div>
        <h2 id="price-range-title">Dónde está el precio de cada acción</h2>
        <p className="muted small">Entre su mínimo y su máximo de 52 semanas, y a qué precio recuperas lo que te costó. En {currency}.</p>
      </div>
      <ul>
        {ranged.length > 0 && <li>{near.length ? <>A {NEAR}% o menos de su máximo: <b>{names(near)}</b>.</> : `Ninguna está a ${NEAR}% o menos de su máximo.`}</li>}
        {ranged.length > 0 && Number(ranged[0].from_high_pct) < -NEAR && <li>La más lejos de su máximo: <b>{ranged[0].ticker}</b>, {Math.abs(Number(ranged[0].from_high_pct)).toFixed(2)}% abajo.</li>}
        {costed.length > 0 && <li>{below.length ? <>{below.length} de {costed.length} {below.length === 1 ? "está" : "están"} por debajo de tu costo. La que más tendría que subir: <b>{below[0].ticker}</b>, {Number(below[0].to_break_even_pct).toFixed(2)}%.</> : "Ninguna está por debajo de tu costo."}</li>}
      </ul>
      <details>
        <summary>Ver cada emisora ({rows.length})</summary>
        <div className="data-table"><div className="tablewrap"><table>
          <caption className="sr">Rango de 52 semanas y precio de recuperación, de la más lejos de su máximo a la más cerca</caption>
          <thead><tr>
            <th scope="col">Emisora</th><th scope="col" className="num col-wide">Precio</th><th scope="col" className="num col-wide">Mínimo</th><th scope="col" className="num col-wide">Máximo</th>
            <th scope="col" className="num">Desde el máximo</th><th scope="col" className="num">Recuperas tu costo en</th>
          </tr></thead>
          <tbody>{[...ranged, ...rest].map((r) => (
            <tr key={r.ticker}>
              <th scope="row"><Link href={`/accion/${encodeURIComponent(r.ticker)}`}>{r.ticker}</Link><small className="src col-narrow">{fmtAmount(r.price, currency)}</small></th>
              <td className="num col-wide">{fmtAmount(r.price, currency)}</td>
              <td className="num col-wide">{fmtAmount(r.low, currency)}{r.low_date && <small className="src">{fmtDay(r.low_date)}</small>}</td>
              <td className="num col-wide">{fmtAmount(r.high, currency)}{r.high_date && <small className="src">{fmtDay(r.high_date)}</small>}</td>
              <td className="num">{r.reason ? "—" : fmtSigned(r.from_high_pct, "%")}<RangeBar place={r.place_pct} />
                {!r.reason && <small className="src col-narrow"><span className="nowrap">{fmtAmount(r.low, currency)}</span> a <span className="nowrap">{fmtAmount(r.high, currency)}</span></small>}</td>
              <td className="num">{r.break_even == null ? "—" : fmtAmount(r.break_even, currency)}{r.break_even != null && <small className="src">{recoverText(r)}</small>}</td>
            </tr>
          ))}</tbody>
        </table></div></div>
      </details>
      <p className="muted small">
        {rest.length > 0 && `Sin rango: ${rest.map((r) => `${r.ticker} (${r.reason})`).join(", ")}. `}
        {partial.length > 0 && `Con menos de 52 semanas de historial: ${partial.map((r) => `${r.ticker} (desde el ${fmtDay(r.since)})`).join(", ")}. `}
        {ranged.length > 0 && `Precios de cierre de ${providers.join(" y ")}, no máximos dentro del día. `}
        {costed.length > 0 && `Recuperas tu costo ${feeText(costed[0])}; no incluye impuestos ni el cambio a pesos. `}
        Describe el pasado: que un precio esté lejos de su máximo no significa que vaya a volver.
      </p>
    </section>
  );
}
