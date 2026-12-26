"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api, fmtAmount, fmtDay, fmtNumber, fmtQuote, plural } from "./lib/api";

const monthFmt = new Intl.DateTimeFormat("es-MX", { month: "long", year: "numeric", timeZone: "UTC" });
const pct = (value) => (value == null ? "—" : `${fmtNumber(value)}%`);

/** Lo que pagaron tus acciones en 12 meses, a tus títulos de hoy, y lo cobrado cada año. No es un pronóstico. */
export default function DividendIncome({ currency }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let alive = true;
    api("/api/v1/portfolio/dividends")
      .then((d) => { if (alive) setData(d); })
      .catch((e) => { if (alive) setError(e.message); });
    return () => { alive = false; };
  }, []);
  if (error) return <p className="notice warn" role="status">No se pudieron cargar los dividendos: {error}</p>;
  if (!data || data.currency !== currency || data.income == null) return null;
  const { payers, without_dividends: none, not_evaluable: unknown, collected, calendar = [] } = data;
  return (
    <section className="card dividend-income" aria-labelledby="dividend-income-title">
      <div>
        <h2 id="dividend-income-title">Lo que pagan tus acciones</h2>
        <p className="muted small">
          Dividendos por acción de los últimos 12 meses, multiplicados por los títulos que tienes hoy. En {currency} y antes de la retención de impuestos. Son pagos pasados: una empresa puede cambiarlos.
        </p>
      </div>
      <dl>
        <div className="portfolio-figure"><dt>En 12 meses</dt><dd>{fmtAmount(data.income, currency)}</dd><dd className="portfolio-figure-sub">{payers.length} de {payers.length + none.length + unknown.length} emisoras pagan{unknown.length > 0 && "; faltan datos de otras"}</dd></div>
        <div className="portfolio-figure"><dt>Sobre lo que te costaron</dt><dd>{pct(data.yield_on_cost_pct)}</dd><dd className="portfolio-figure-sub">de todas tus posiciones</dd></div>
        <div className="portfolio-figure"><dt>Sobre lo que valen hoy</dt><dd>{pct(data.yield_pct)}</dd><dd className="portfolio-figure-sub">de todas tus posiciones</dd></div>
        {collected[0] && <div className="portfolio-figure"><dt>Cobrado en {collected[0].year}</dt><dd>{fmtAmount(collected[0].net, currency)}</dd><dd className="portfolio-figure-sub">neto, según tu libro</dd></div>}
      </dl>
      {calendar.length > 0 && (
        <details>
          <summary>Cuándo suelen pagar ({plural(calendar.length, "mes", "meses")})</summary>
          <p className="muted small">Estimado: repite las fechas del último año, con el importe por acción del pago más reciente y tus títulos de hoy, antes de la retención. No son fechas anunciadas. La fecha es la de corte aproximada: para cobrar hay que tener la acción desde antes, y el dinero suele llegar días o semanas después.</p>
          <div className="data-table"><div className="tablewrap"><table>
            <caption className="sr">Dividendos estimados de los próximos meses</caption>
            <thead><tr><th scope="col">Mes de corte</th><th scope="col">Emisoras</th><th scope="col" className="num">Estimado</th></tr></thead>
            <tbody>{calendar.map((m) => (
              <tr key={m.month}>
                <th scope="row">{monthFmt.format(new Date(`${m.month}-01T00:00:00Z`))}</th>
                <td>{m.payments.map((p) => <div key={`${p.ticker}${p.around}`}>{p.ticker} <span className="muted small">cerca del {Number(p.around.slice(8))}: {fmtAmount(p.income, currency)}</span></div>)}</td>
                <td className="num">{fmtAmount(m.income, currency)}</td>
              </tr>
            ))}</tbody>
          </table></div></div>
        </details>
      )}
      {payers.length > 0 && (
        <details>
          <summary>Ver cada emisora ({payers.length})</summary>
          <div className="data-table"><div className="tablewrap"><table>
            <caption className="sr">Dividendos de los últimos 12 meses por emisora</caption>
            <thead><tr><th scope="col">Emisora</th><th scope="col" className="num col-wide">Por acción</th><th scope="col" className="num col-wide">Pagos</th><th scope="col" className="num col-wide">Última fecha ex-div.</th><th scope="col" className="num">12 meses</th><th scope="col" className="num">Sobre costo</th><th scope="col" className="num col-wide">Sobre valor</th></tr></thead>
            <tbody>{payers.map((r) => (
              <tr key={r.ticker}>
                <th scope="row"><Link href={`/accion/${encodeURIComponent(r.ticker)}`}>{r.ticker}</Link></th>
                <td className="num col-wide">{fmtQuote(r.per_share, currency)}</td><td className="num col-wide">{r.payments}</td><td className="num col-wide">{fmtDay(r.last_ex)}</td>
                <td className="num">{fmtAmount(r.income, currency)}</td><td className="num">{pct(r.yield_on_cost_pct)}</td><td className="num col-wide">{pct(r.yield_pct)}</td>
              </tr>
            ))}</tbody>
          </table></div></div>
        </details>
      )}
      {collected.length > 1 && (
        <details>
          <summary>Cobrado cada año ({collected.length})</summary>
          <div className="data-table"><div className="tablewrap"><table>
            <caption className="sr">Dividendos cobrados por año</caption>
            <thead><tr><th scope="col">Año</th><th scope="col" className="num">Dividendos</th><th scope="col" className="num">Retención</th><th scope="col" className="num">Neto</th></tr></thead>
            <tbody>{collected.map((r) => <tr key={r.year}><th scope="row">{r.year}</th><td className="num">{fmtAmount(r.gross, currency)}</td><td className="num">{fmtAmount(r.withheld, currency)}</td><td className="num">{fmtAmount(r.net, currency)}</td></tr>)}</tbody>
          </table></div></div>
        </details>
      )}
      <p className="muted small">
        {none.length > 0 && `Sin dividendos en ese periodo: ${none.join(", ")}. `}
        {unknown.length > 0 && `No evaluable: ${unknown.map((r) => `${r.ticker} (${r.reason})`).join(", ")}. Descarga su historial en Técnico. `}
        Deducido de los cierres ajustados guardados hasta el {fmtDay(data.as_of)}.
      </p>
    </section>
  );
}
