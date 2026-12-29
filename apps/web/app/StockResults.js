"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api, fmtAmount, fmtDateTime, fmtDay, fmtGain, fmtSigned, signClass } from "./lib/api";
import { downloadCsv } from "./lib/csv";
import Icon from "./lib/Icon";
import { SortHead, sortRows, useSort } from "./lib/Sortable";
import Value from "./lib/Value";

const COLUMNS = [
  { key: "ticker", label: "Emisora", text: true },
  { key: "bought", label: "Compraste", wide: true },
  { key: "realized", label: "En ventas", wide: true },
  { key: "unrealized", label: "Sin vender", wide: true, value: (r) => (r.held ? r.unrealized : null) },
  { key: "dividends", label: "Dividendos", wide: true },
  { key: "total", label: "Total" },
  { key: "total_pct", label: "Total %" },
];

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
  const [sort, toggle] = useSort("total");
  if (error && !data) return <p className="notice warn" role="status">No se pudo cargar la ganancia por acción: {error}</p>;
  const found = data?.[currency];
  if (!found) return null;
  const { totals: t, rows, unpriced, splits = [], fund } = found;
  const columns = fund?.ticker ? [...COLUMNS, { key: "versus", label: `Frente a ${fund.ticker}`, wide: true }] : COLUMNS;
  const sorted = sortRows(rows, sort, columns);
  const download = () => downloadCsv("ganancia-por-accion.csv", [[...columns.map((c) => c.label), "Moneda", "La tienes", "Estimada"], ...sorted.map((r) => [...columns.map((c) => (c.value ? c.value(r) : r[c.key])), currency, r.held ? "Sí" : "No", r.estimated ? "Sí" : "No"])]);
  const estimated = rows.filter((r) => r.estimated).map((r) => r.ticker);
  const priced = rows.filter((r) => r.total != null);
  const best = priced[0];
  const worst = priced.at(-1);
  const held = rows.filter((r) => r.held).length;
  const compared = rows.filter((r) => r.versus != null);
  const ahead = compared.filter((r) => Number(r.versus) > 0).length;
  return (
    <section className="card stock-results" aria-labelledby="stock-results-title">
      <div>
        <h2 id="stock-results-title">Cuánto has ganado con cada acción</h2>
        <p className="muted small">
          Todo lo que registra tu libro, también lo que ya vendiste, en {currency} y con comisiones. No es tu ganancia fiscal.
        </p>
      </div>
      <dl>
        <Figure label="Ganancia total" value={t.total} currency={currency} sub={t.total_pct == null ? (splits.length ? "falta aclarar un split" : "falta algún precio") : `${fmtSigned(t.total_pct, "%")} de todo lo que compraste`} />
        <Figure label="En ventas" value={t.realized} currency={currency} />
        <Figure label="Sin vender" value={t.unrealized} currency={currency} />
        <Figure label="Dividendos netos" value={t.dividends} currency={currency} />
        {fund?.ticker && <Figure label="Frente al S&P 500" value={t.versus} currency={currency} sub={t.versus == null ? "falta algún dato" : `al ${fmtDay(fund.as_of)}: tú ${fmtGain(t.compared, currency)}; ${fund.ticker} ${fmtGain(t.index, currency)}`} />}
      </dl>
      {priced.length > 1 && <p>
        La mejor: <b>{best.ticker}</b> ({fmtGain(best.total, currency)}). La peor: <b>{worst.ticker}</b> ({fmtGain(worst.total, currency)}).
        {compared.length > 0 && ` ${ahead} de ${compared.length} superan al S&P 500.`}
      </p>}
      <details>
        <summary>Ver cada emisora ({rows.length}; tienes {held})</summary>
        <div className="data-table"><div className="tablewrap"><table>
          <caption className="sr">Ganancia por emisora</caption>
          <SortHead columns={columns} sort={sort} onSort={toggle} />
          <tbody>{sorted.map((r) => (
            <tr key={r.ticker}>
              <th scope="row"><Link href={`/accion/${encodeURIComponent(r.ticker)}`}>{r.ticker}</Link>{!r.held && <small className="src">Vendida</small>}{r.estimated && <small className="src">Estimada</small>}</th>
              <td className="num col-wide">{fmtAmount(r.bought, currency)}</td>
              <td className="num col-wide">{fmtGain(r.realized, currency)}</td>
              <td className="num col-wide">{r.held ? fmtGain(r.unrealized, currency) : "—"}</td>
              <td className="num col-wide">{fmtGain(r.dividends, currency)}</td>
              <td className={`num ${signClass(r.total)}`}>
                <Value>{fmtGain(r.total, currency)}</Value>
                {Number(r.realized) !== 0 && <small className="src col-narrow">ventas <span className="nowrap">{fmtGain(r.realized, currency)}</span></small>}
                {r.held && <small className="src col-narrow">sin vender <span className="nowrap">{fmtGain(r.unrealized, currency)}</span></small>}
                {Number(r.dividends) !== 0 && <small className="src col-narrow">dividendos <span className="nowrap">{fmtGain(r.dividends, currency)}</span></small>}
                {r.versus != null && <small className="src col-narrow">frente a {fund.ticker} <span className="nowrap">{fmtGain(r.versus, currency)}</span></small>}
              </td>
              <td className={`num ${signClass(r.total_pct)}`}>{fmtSigned(r.total_pct, "%")}</td>
              {fund?.ticker && <td className={`num col-wide ${signClass(r.versus)}`}>{fmtGain(r.versus, currency)}</td>}
            </tr>
          ))}</tbody>
        </table></div></div>
        <button type="button" className="ghost table-download" onClick={download}><Icon name="download" /> Descargar CSV</button>
      </details>
      <p className="muted small">
        {unpriced.length > 0 && `Sin precio guardado: ${unpriced.join(", ")}; por eso no hay total. `}
        {splits.length > 0 && `Sin ganancia de ${splits.map((s) => `${s.ticker}: ${s.reason}`).join("; ")}. Por eso no hay total. `}
        {estimated.length > 0 && `Con compras o ventas estimadas: ${estimated.join(", ")}. `}
        {found.price_at && `Precio más antiguo: ${fmtDateTime(found.price_at)} · `}
        El porcentaje es sobre todas tus compras, aunque hayas vuelto a invertir el dinero de una venta.
        {fund?.ticker && ` Frente a ${fund.ticker}: cada compra se repite en ese fondo el mismo día y sale cuando vendiste, con sus dividendos reinvertidos. Los dos se miden al cierre del ${fmtDay(fund.as_of)}, así que no incluye lo que tus acciones se hayan movido después.${fund.other_day?.length ? ` ${fund.other_day.join(", ")}: sin cierre de ese día, con su último precio.` : ""} Describe el pasado; no dice qué conviene.`}
        {fund?.reason && ` Sin comparación con el S&P 500: ${fund.reason}.`}
      </p>
    </section>
  );
}
