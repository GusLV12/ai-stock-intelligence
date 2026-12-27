"use client";

import { useEffect, useState } from "react";
import { api, fmtAmount, fmtDay, fmtGain, fmtSigned, plural, signClass } from "./lib/api";
import Value from "./lib/Value";

/** Cada año en una ficha: lo que metiste, compraste, vendiste y cobraste, y cómo le fue a tus acciones. */
export default function YearByYear({ currency }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let alive = true;
    api("/api/v1/portfolio/by-year")
      .then((d) => { if (alive) setData(d); })
      .catch((e) => { if (alive) setError(e.message); });
    return () => { alive = false; };
  }, []);
  if (error) return <p className="notice warn" role="status">No se pudo cargar tu resumen por año: {error}</p>;
  const found = data?.[currency];
  if (!found?.years.length) return null;
  const money = (v) => fmtAmount(v, currency);
  const firstYear = found.from && Number(found.from.slice(0, 4)), lastYear = found.to && Number(found.to.slice(0, 4));
  /** Los días que cubre el resultado, cuando no son el año completo. */
  const span = (year) => [year === firstYear && `desde el ${fmtDay(found.from)}`, year === lastYear && `hasta el ${fmtDay(found.to)}`].filter(Boolean).join(" ");
  return <section className="card year-by-year" aria-labelledby="by-year-title">
    <div>
      <h2 id="by-year-title">Año por año</h2>
      <p className="muted small">En {currency}, según tu libro.{found.pending > 0 && ` Las compras y ventas no incluyen ${plural(found.pending, "operación", "operaciones")} de tus PDF que todavía no ${found.pending === 1 ? "está" : "están"} en tu libro.`}</p>
    </div>
    <div className="year-cards">{found.years.map((y) => <article key={y.year} aria-label={String(y.year)}>
      <h3>{y.year}</h3>
      <dl>
        {y.gain != null && <div className="year-main"><dt>Resultado de tus acciones</dt><dd className={signClass(y.gain)}><Value>{fmtGain(y.gain, currency)}</Value></dd>
          <dd className="muted small">{fmtSigned(y.twr_pct, "%")}{y.index_pct != null && `; el S&P 500, ${fmtSigned(y.index_pct, "%")}`}{span(y.year) && ` · ${span(y.year)}`}</dd></div>}
        <div><dt>Metiste, menos retiros</dt><dd>{money(y.net)}</dd></div>
        <div><dt>Compraste</dt><dd>{money(y.bought)}</dd></div>
        <div><dt>Vendiste</dt><dd>{money(y.sold)}</dd></div>
        <div><dt>Ganado al vender</dt><dd className={signClass(y.realized)}>{fmtGain(y.realized, currency)}</dd></div>
        <div><dt>Dividendos, ya sin retención</dt><dd>{money(y.dividends)}</dd></div>
        <div><dt>Comisiones</dt><dd>{money(y.fees)}</dd></div>
      </dl>
      {y.estimated > 0 && <p className="muted small">{y.estimated === 1 ? "Incluye 1 movimiento estimado" : `Incluye ${y.estimated} movimientos estimados`}: la fecha y el precio pueden cambiar.</p>}
    </article>)}</div>
    <p className="muted small">El resultado cuenta también lo que subió o bajó lo que conservas; por eso no es igual a lo ganado al vender. Los porcentajes no toman tus aportaciones como ganancia (TWR). Lo ganado al vender usa las primeras compras (FIFO) y no es tu ganancia fiscal.</p>
  </section>;
}
