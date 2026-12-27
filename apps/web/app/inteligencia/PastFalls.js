"use client";

import { useEffect, useState } from "react";
import { api, fmtDay, fmtGain, fmtSigned, providerLabel, signClass } from "../lib/api";
import Loading from "../lib/Loading";
import { usd, useGuard } from "./shared";

const move = (v) => fmtSigned(Number(v) * 100, "%");
const money = (v) => fmtGain(v, "USD");

function Positions({ rows }) {
  return <div className="tablewrap"><table className="outlook-table">
    <caption className="sr">Cambio de cada posición</caption>
    <thead><tr><th scope="col">Emisora</th><th scope="col" className="num">Cambio</th><th scope="col" className="num">USD</th></tr></thead>
    <tbody>{rows.map((r) => <tr key={r.ticker}>
      <th scope="row">{r.ticker}{r.estimated && <small className="src">Estimada</small>}</th>
      <td className={`num ${signClass(r.change)}`}>{move(r.change)}</td><td className={`num ${signClass(r.change_usd)}`}>{money(r.change_usd)}</td>
    </tr>)}</tbody>
  </table></div>;
}

function Fall({ d }) {
  const title = `Del ${fmtDay(d.from)} al ${fmtDay(d.to)}`, guessed = Math.round(Number(d.estimated_weight) * 100);
  return <li className="past-fall">
    <h3>{title}</h3>
    <dl>
      <div><dt>Tu cartera de hoy</dt><dd className={signClass(d.portfolio)}>{move(d.portfolio)}</dd><dd className="muted small">{money(d.change_usd)} USD</dd></div>
      <div><dt>S&P 500</dt><dd className={signClass(d.index)}>{move(d.index)}</dd><dd className="muted small">{d.recovered ? `Volvió a su máximo el ${fmtDay(d.recovered)}` : "Todavía no vuelve a su máximo"}</dd></div>
    </dl>
    <details><summary>Ver cada emisora</summary><Positions rows={d.positions} /></details>
    {guessed > 0 && <p className="muted small">El {guessed}% de tu cartera es una estimación: esas emisoras no tienen cierres de esas fechas.</p>}
  </li>;
}

/** La cartera de hoy en las caídas reales del índice y si cayera un 10, 20 o 30 %. No es una predicción. */
export default function PastFalls() {
  const guard = useGuard();
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let alive = true;
    api("/api/v1/portfolio/past-falls").then((d) => { if (alive) setData(d); }).catch((e) => { if (alive && !guard(e)) setError(e.message); });
    return () => { alive = false; };
  }, [guard]);
  if (error) return <p role="alert" className="error">{error}</p>;
  if (!data) return <Loading label="Buscando caídas pasadas…" rows={[160]} />;
  return <section className="card past-falls" aria-labelledby="past-falls-title">
    <h2 id="past-falls-title">Si se repitiera una caída del mercado</h2>
    {!data.evaluable ? <p>{data.reason}</p> : <>
      <p className="muted">Aplica a los {usd(data.value_usd)} que tienes hoy lo que hizo cada una de tus emisoras en las mayores caídas del S&P 500 desde el {fmtDay(data.from)}.</p>
      {data.falls.length ? <ul className="past-falls-list">{data.falls.map((f) => <Fall key={f.from} d={f} />)}</ul> : <p>El S&P 500 no cayó 8% o más en ese periodo.</p>}
      <h3 id="drops-title">¿Y si cayera de otra forma?</h3>
      <div className="tablewrap"><table className="outlook-table" aria-labelledby="drops-title">
        <thead><tr><th scope="col">Si el S&P 500 cae</th><th scope="col" className="num">Tu cartera</th><th scope="col" className="num">USD</th></tr></thead>
        <tbody>{data.drops.map((r) => <tr key={r.index}><th scope="row">{Math.round(Math.abs(r.index) * 100)}%</th><td className="num neg">{move(r.portfolio)}</td><td className="num neg">{money(r.change_usd)}</td></tr>)}</tbody>
      </table></div>
      <p className="muted small">
        Esta tabla usa la beta de cada emisora: cuánto se ha movido, en promedio, por cada 1% del índice. En una caída fuerte suelen moverse más juntas, así que puede quedarse corta.
        {data.excluded.length > 0 && ` Sin valor en dólares, no se cuentan: ${data.excluded.join(", ")}.`} El efectivo no cambia. No incluye dividendos, impuestos ni cambios del dólar. Cierres hasta el {fmtDay(data.to)} ({data.providers.map(providerLabel).join(" y ")}); el índice se mide con {data.index}.
      </p>
      <p className="muted small">No es una predicción: la próxima caída puede ser peor o golpear a otras empresas. Además, son las emisoras que tienes hoy, que ya sobrevivieron a esas caídas.</p>
    </>}
  </section>;
}
