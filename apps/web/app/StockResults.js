"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api, fmtAmount, fmtDateTime, fmtGain, fmtSigned, signClass } from "./lib/api";
import Value from "./lib/Value";

function Figure({ label, value, sub, currency }) {
  return <div className="portfolio-figure"><dt>{label}</dt><dd className={signClass(value)}><Value>{fmtGain(value, currency)}</Value></dd>{sub && <dd className="portfolio-figure-sub">{sub}</dd>}</div>;
}

/** Ganancia por emisora y dinero metido. `version` cambia con cada actualización de precios del portafolio, para que
    todas las cifras vayan a la par; mientras no haya portafolio no se pide nada. */
export function useStockResults(version) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => {
    if (!version) return;
    let alive = true;
    api("/api/v1/portfolio/results")
      .then((d) => { if (alive) { setData(d.by_currency); setError(""); } })
      .catch((e) => { if (alive) setError(e.message); });
    return () => { alive = false; };
  }, [version]);
  return { data, error };
}

/** Lo ganado con cada emisora desde el principio: ventas, lo que sigue en cartera y dividendos. Sale del libro. */
export default function StockResults({ currency, results: { data, error } }) {
  if (error && !data) return <p className="notice warn" role="status">No se pudo cargar la ganancia por acción: {error}</p>;
  const found = data?.[currency];
  if (!found) return null;
  const { totals: t, rows, unpriced } = found;
  const estimated = rows.filter((r) => r.estimated).map((r) => r.ticker);
  const priced = rows.filter((r) => r.total != null);
  const best = priced[0];
  const worst = priced.at(-1);
  const held = rows.filter((r) => r.held).length;
  return (
    <section className="card stock-results" aria-labelledby="stock-results-title">
      <div>
        <h2 id="stock-results-title">Cuánto has ganado con cada acción</h2>
        <p className="muted small">
          Todo lo que registra tu libro, también lo que ya vendiste, en {currency} y con comisiones. No es tu ganancia fiscal.
        </p>
      </div>
      <dl>
        <Figure label="Ganancia total" value={t.total} currency={currency} sub={t.total_pct == null ? "falta algún precio" : `${fmtSigned(t.total_pct, "%")} de todo lo que compraste`} />
        <Figure label="En ventas" value={t.realized} currency={currency} />
        <Figure label="Sin vender" value={t.unrealized} currency={currency} />
        <Figure label="Dividendos netos" value={t.dividends} currency={currency} />
      </dl>
      {priced.length > 1 && <p>
        La mejor: <b>{best.ticker}</b> ({fmtGain(best.total, currency)}). La peor: <b>{worst.ticker}</b> ({fmtGain(worst.total, currency)}).
      </p>}
      <details>
        <summary>Ver cada emisora ({rows.length}; tienes {held})</summary>
        <div className="data-table"><div className="tablewrap"><table>
          <caption className="sr">Ganancia por emisora, de mayor a menor</caption>
          <thead><tr><th scope="col">Emisora</th><th scope="col" className="num col-wide">Compraste</th><th scope="col" className="num col-wide">En ventas</th><th scope="col" className="num col-wide">Sin vender</th><th scope="col" className="num col-wide">Dividendos</th><th scope="col" className="num">Total</th><th scope="col" className="num">Total %</th></tr></thead>
          <tbody>{rows.map((r) => (
            <tr key={r.ticker}>
              <th scope="row"><Link href={`/accion/${encodeURIComponent(r.ticker)}`}>{r.ticker}</Link>{!r.held && <small className="src">Vendida</small>}{r.estimated && <small className="src">Estimada</small>}</th>
              <td className="num col-wide">{fmtAmount(r.bought, currency)}</td>
              <td className="num col-wide">{fmtGain(r.realized, currency)}</td>
              <td className="num col-wide">{r.held ? fmtGain(r.unrealized, currency) : "—"}</td>
              <td className="num col-wide">{fmtGain(r.dividends, currency)}</td>
              <td className={`num ${signClass(r.total)}`}>
                <Value>{fmtGain(r.total, currency)}</Value>
                {Number(r.realized) !== 0 && <small className="src col-narrow">ventas {fmtGain(r.realized, currency)}</small>}
                {r.held && <small className="src col-narrow">sin vender {fmtGain(r.unrealized, currency)}</small>}
                {Number(r.dividends) !== 0 && <small className="src col-narrow">dividendos {fmtGain(r.dividends, currency)}</small>}
              </td>
              <td className={`num ${signClass(r.total_pct)}`}>{fmtSigned(r.total_pct, "%")}</td>
            </tr>
          ))}</tbody>
        </table></div></div>
      </details>
      <p className="muted small">
        {unpriced.length > 0 && `Sin precio guardado: ${unpriced.join(", ")}; por eso no hay total. `}
        {estimated.length > 0 && `Con compras o ventas estimadas: ${estimated.join(", ")}. `}
        {found.price_at && `Precio más antiguo: ${fmtDateTime(found.price_at)} · `}
        El porcentaje es sobre todas tus compras, aunque hayas vuelto a invertir el dinero de una venta.
      </p>
    </section>
  );
}
