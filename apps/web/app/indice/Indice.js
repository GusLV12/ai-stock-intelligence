"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { api, ApiError, fmtAmount, fmtDay, fmtGain, fmtSigned, plural, signClass } from "../lib/api";
import Loading from "../lib/Loading";
import { SortHead, sortRows, useSort } from "../lib/Sortable";
import Value from "../lib/Value";

const CURRENCY = "USD";
const KINDS = { first: "Primera compra", below: "Añadir por debajo de tu costo", above: "Añadir por encima de tu costo" };
const FEW = 20; // con menos compras, un porcentaje de aciertos dice poco
const gain = (v) => fmtGain(v, CURRENCY);
const points = (v) => (v == null ? "—" : `${fmtSigned(v)} pts`);
const months = (n) => plural(n, "mes", "meses");

function Money({ value }) {
  return <td className={`num ${signClass(value)}`}><Value>{gain(value)}</Value></td>;
}

function Summary({ data }) {
  const { totals: t, fund } = data;
  const year = data.years.at(-1);
  const figure = (label, value, own, index) => <div className="portfolio-figure">
    <dt>{label}</dt><dd className={signClass(value)}><Value>{gain(value)}</Value></dd>
    <dd className="portfolio-figure-sub">{value == null ? "falta algún dato" : `tú ${gain(own)}; ${fund.ticker} ${gain(index)}`}</dd>
  </div>;
  return <section className="card stock-results" aria-labelledby="ahead-title">
    <h2 id="ahead-title">Tu ventaja</h2>
    <dl>
      {figure("Desde tu primera compra", t.versus, t.total, t.index)}
      {year && figure(`En ${year.year}`, year.versus, year.own, year.index)}
    </dl>
    {fund.reason && <p className="notice warn" role="status">Sin comparación con el S&P 500: {fund.reason}.</p>}
    {data.years_reason ? !fund.reason && <p className="notice warn" role="status">No se puede repartir por año: {data.years_reason}.</p> : <div className="tablewrap"><table className="versus-table">
      <caption className="sr">Ventaja por año, en dólares</caption>
      <thead><tr><th scope="col">Año</th><th scope="col" className="num">Tus acciones</th><th scope="col" className="num">{fund.ticker}</th><th scope="col" className="num">Ventaja</th></tr></thead>
      <tbody>{[...data.years].reverse().map((y) => <tr key={y.year}>
        <th scope="row">{y.year}{y.missing.length > 0 && <small className="src">Sin datos suficientes de {y.missing.join(", ")}</small>}</th>
        <td className="num">{gain(y.own)}</td><td className="num">{gain(y.index)}</td><Money value={y.versus} />
      </tr>)}</tbody>
    </table></div>}
    <p className="muted small">
      Cada compra se repite en {fund.ticker ?? "un fondo del S&P 500"} el mismo día y sale cuando vendiste. Incluye tus dividendos netos y los del fondo, no impuestos.
      {fund.as_of && ` Los dos se miden al cierre del ${fmtDay(fund.as_of)}: lo que tus acciones se hayan movido después no cuenta, y por eso tu ganancia no es la de Portafolio.`}
      {fund.other_day?.length > 0 && ` ${fund.other_day.join(", ")}: sin cierre de ese día, con su último precio.`}
      {data.years.length > 1 && " Cada año empieza con lo que valían tus acciones, así que la ventaja de los años no suma exactamente la total."}
    </p>
  </section>;
}

function Contributors({ data }) {
  const year = data.years.at(-1)?.year;
  const [picked, setPicked] = useState("total");
  // Al empezar un año puede no haber todavía nada que comparar en él.
  const inYear = data.rows.some((r) => Number(r.year) !== 0);
  const chosen = inYear ? picked : "total";
  const [sort, toggle] = useSort("versus");
  const key = chosen === "year" && year ? "year" : "versus";
  const known = data.rows.filter((r) => r[key] != null && Number(r[key]) !== 0).sort((a, b) => Number(b[key]) - Number(a[key]));
  if (!known.length) return null;
  const up = known.filter((r) => Number(r[key]) > 0).slice(0, 5);
  const down = known.filter((r) => Number(r[key]) < 0).slice(-5).reverse();
  const top = Math.max(...known.map((r) => Math.abs(Number(r[key]))));
  const columns = [{ key: "ticker", label: "Emisora", text: true }, ...(year ? [{ key: "year", label: `En ${year}` }] : []), { key: "versus", label: "Total" }];
  const list = (title, rows) => <div>
    <h3>{title}</h3>
    {rows.length ? <ul className="versus-bars">{rows.map((r) => <li key={r.ticker}>
      <Link href={`/accion/${encodeURIComponent(r.ticker)}`}>{r.ticker}</Link>
      <span className={`versus-bar ${signClass(r[key])}`} aria-hidden="true"><span style={{ width: `${Math.max(1, Math.abs(Number(r[key])) / top * 100)}%` }} /></span>
      <span className={`num ${signClass(r[key])}`}>{gain(r[key])}</span>
    </li>)}</ul> : <p className="muted">Ninguna.</p>}
  </div>;
  const estimated = data.rows.filter((r) => r.estimated).map((r) => r.ticker);
  return <section className="card stock-results" aria-labelledby="who-title">
    <h2 id="who-title">Quién suma y quién resta</h2>
    {year && inYear && <div className="segmented" role="group" aria-label="Periodo">
      <button type="button" aria-pressed={key === "versus"} onClick={() => setPicked("total")}>Desde el inicio</button>
      <button type="button" aria-pressed={key === "year"} onClick={() => setPicked("year")}>En {year}</button>
    </div>}
    <div className="versus-sides">{list("Las que más suman", up)}{list("Las que más restan", down)}</div>
    <details>
      <summary>Ver cada emisora ({data.rows.length})</summary>
      <div className="data-table"><div className="tablewrap"><table className="versus-table">
        <caption className="sr">Ventaja por emisora, en dólares</caption>
        <SortHead columns={columns} sort={sort} onSort={toggle} />
        <tbody>{sortRows(data.rows, sort, columns).map((r) => <tr key={r.ticker}>
          <th scope="row"><Link href={`/accion/${encodeURIComponent(r.ticker)}`}>{r.ticker}</Link>{!r.held && <small className="src">Vendida</small>}{r.estimated && <small className="src">Estimada</small>}</th>
          {year && <Money value={r.year} />}<Money value={r.versus} />
        </tr>)}</tbody>
      </table></div></div>
    </details>
    {estimated.length > 0 && <p className="muted small">Con compras estimadas, de fecha y precio aproximados: {estimated.join(", ")}. Su ventaja puede cambiar al cargar el estado de cuenta.</p>}
  </section>;
}

function Ahead({ row, month }) {
  const value = row.ahead[month];
  if (value == null) return <td className="num muted">{row.waiting.includes(month) ? "Aún no" : "—"}</td>;
  return <td className={`num ${signClass(value)}`}>{points(value)}</td>;
}

function Decisions({ data: d }) {
  const [month, setMonth] = useState(3);
  if (d.reason) return <section className="card stock-results" aria-labelledby="buys-title"><h2 id="buys-title">Tus compras contra el índice</h2><p>No se puede evaluar: {d.reason}.</p></section>;
  const chosen = d.horizons.find((h) => h.months === month);
  return <section className="card stock-results" aria-labelledby="buys-title">
    <h2 id="buys-title">Tus compras contra el índice</h2>
    <p>Cuánto subió cada acción después de comprarla menos lo que subió {d.fund} en el mismo tiempo, aunque ya la hayas vendido.</p>
    <div className="tablewrap"><table className="versus-table">
      <caption className="sr">Compras que superaron al índice, por plazo</caption>
      <thead><tr><th scope="col">Después de</th><th scope="col" className="num">Le ganaron</th><th scope="col" className="num">Compra típica</th></tr></thead>
      <tbody>{d.horizons.map((h) => <tr key={h.months}>
        <th scope="row">{months(h.months)}{h.waiting > 0 && <small className="src">{plural(h.waiting, "compra aún no llega", "compras aún no llegan")}</small>}</th>
        <td className="num">{h.count ? <>{h.beat_pct}%<small className="src">{h.beat} de {h.count}</small></> : "—"}</td>
        <td className={`num ${signClass(h.median_points)}`}>{points(h.median_points)}</td>
      </tr>)}</tbody>
    </table></div>
    <div className="segmented" role="group" aria-label="Plazo">
      {d.horizons.map((h) => <button key={h.months} type="button" aria-pressed={h.months === month} onClick={() => setMonth(h.months)}>{months(h.months)}</button>)}
    </div>
    <div className="tablewrap"><table className="versus-table">
      <caption className="sr">Resultado por tipo de compra después de {months(month)}</caption>
      <thead><tr><th scope="col">Tipo de compra</th><th scope="col" className="num">Le ganaron</th><th scope="col" className="num">Compra típica</th></tr></thead>
      <tbody>{Object.entries(KINDS).map(([kind, label]) => {
        const k = chosen.kinds[kind];
        return <tr key={kind}><th scope="row">{label}{k.count > 0 && k.count < FEW && <small className="src">Son pocas para sacar conclusiones</small>}</th>
          <td className="num">{k.count ? <>{k.beat_pct}%<small className="src">{k.beat} de {k.count}</small></> : "—"}</td>
          <td className={`num ${signClass(k.median_points)}`}>{points(k.median_points)}</td></tr>;
      })}</tbody>
    </table></div>
    <details>
      <summary>Ver cada compra ({d.count})</summary>
      <div className="tablewrap versus-buys" tabIndex={0} role="region" aria-label="Compras, con desplazamiento"><table className="versus-table">
        <caption className="sr">Cada compra frente al índice, en puntos porcentuales</caption>
        <thead><tr><th scope="col">Compra</th>{d.horizons.map((h) => <th key={h.months} scope="col" className="num">{months(h.months)}</th>)}</tr></thead>
        <tbody>{d.rows.map((r) => <tr key={`${r.ticker}-${r.date}`}>
          <th scope="row">{r.ticker}<small className="src">{fmtDay(r.date)} · {fmtAmount(r.amount, CURRENCY)}</small></th>
          {d.horizons.map((h) => <Ahead key={h.months} row={r} month={h.months} />)}
        </tr>)}</tbody>
      </table></div>
    </details>
    <p className="muted small">
      «Compra típica» es la mediana: la mitad de tus compras quedó por encima. Las compras del mismo día y emisora cuentan como una, y no se cuentan los fondos del S&P 500 ni las de fecha estimada. Muchas coinciden en el tiempo, así que no son pruebas independientes.
      {d.unknown.length > 0 && ` Sin cierres suficientes para algunas compras de ${d.unknown.join(", ")}.`}
    </p>
  </section>;
}

function Adjusted({ data, reason }) {
  const [chosen, setChosen] = useState("year");
  const both = data?.year && data?.all;
  const a = both ? data[chosen] : data?.year ?? data?.all;
  if (!a) return <section className="card stock-results" aria-labelledby="risk-title"><h2 id="risk-title">Con el mismo movimiento de mercado</h2><p>{reason ? `No se puede evaluar. ${reason.replace(/\.?$/, ".")}` : "Hacen falta al menos 60 días con cierres tuyos y del índice."}</p></section>;
  return <section className="card stock-results" aria-labelledby="risk-title">
    <h2 id="risk-title">Con el mismo movimiento de mercado</h2>
    {both && <div className="segmented" role="group" aria-label="Periodo de la medición">
      <button type="button" aria-pressed={chosen === "year"} onClick={() => setChosen("year")}>Último año</button>
      <button type="button" aria-pressed={chosen === "all"} onClick={() => setChosen("all")}>Todo</button>
    </div>}
    <p>Por cada 1% que se movió el índice, tu cartera se movió en promedio <b>{Math.abs(Number(a.beta)).toFixed(2)}%</b>{Number(a.beta) < 0 && " en sentido contrario"}.</p>
    <dl>
      <div className="portfolio-figure"><dt>Tu rendimiento</dt><dd className={signClass(a.own_pct)}>{fmtSigned(a.own_pct, "%")}</dd></div>
      <div className="portfolio-figure"><dt>El índice con ese movimiento</dt><dd className={signClass(a.same_risk_pct)}>{fmtSigned(a.same_risk_pct, "%")}</dd><dd className="portfolio-figure-sub">sin ajustar, {fmtSigned(a.index_pct, "%")}</dd></div>
      <div className="portfolio-figure"><dt>Lo que añadiste</dt><dd className={signClass(a.extra_points)}>{points(a.extra_points)}</dd></div>
    </dl>
    <p className="notice" role="note">{a.clear
      ? `La diferencia es mayor que el azar habitual de tus propios días: entre ${fmtSigned(a.annual_low_pct, "%")} y ${fmtSigned(a.annual_high_pct, "%")} al año. No asegura que se repita.`
      : `Todavía no se distingue de la suerte: con tus altibajos, lo que añades al año podría estar entre ${fmtSigned(a.annual_low_pct, "%")} y ${fmtSigned(a.annual_high_pct, "%")}.`}</p>
    <h3>¿Y con una parte fija en el índice?</h3>
    <div className="tablewrap"><table className="versus-table">
      <caption className="sr">Rendimiento y mayor caída según la parte en el índice</caption>
      <thead><tr><th scope="col">En el índice</th><th scope="col" className="num">Rendimiento</th><th scope="col" className="num">Mayor caída</th></tr></thead>
      <tbody>{a.blend.map((b) => <tr key={b.index_share}><th scope="row">{b.index_share}%{b.index_share === 0 && <small className="src">Lo que hiciste</small>}</th>
        <td className={`num ${signClass(b.twr_pct)}`}>{fmtSigned(b.twr_pct, "%")}</td><td className="num">{fmtSigned(b.worst_fall_pct, "%")}</td></tr>)}</tbody>
    </table></div>
    <p className="muted small">Del {fmtDay(a.from)} al {fmtDay(a.to)}, el último día documentado ({a.days} días). Son rendimientos sin el efecto de tus aportaciones, así que un periodo con poco dinero pesa igual que uno con mucho. La mezcla supone ajustar la proporción cada día, sin costos.</p>
  </section>;
}

function Blend({ rows }) {
  if (!rows) return null;
  const parts = rows.filter((b) => b.index_share > 0 && b.index_share < 100);
  return <section className="card stock-results" aria-labelledby="blend-title">
    <h2 id="blend-title">Una parte de cada compra en el índice</h2>
    <p>Si de cada compra hubieras puesto una parte en el índice y el resto en la misma acción:</p>
    <dl>{parts.map((b) => <div key={b.index_share} className="portfolio-figure"><dt>{b.index_share}% en el índice</dt><dd className={signClass(b.gain)}><Value>{gain(b.gain)}</Value></dd>
      <dd className="portfolio-figure-sub">{gain(b.extra)} frente a lo que hiciste</dd></div>)}</dl>
  </section>;
}

/** Yo contra el S&P 500: ventaja, quién la explica, cada compra contra el índice y el efecto del riesgo. Solo lee. */
export default function Indice() {
  const router = useRouter();
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let alive = true;
    api("/api/v1/portfolio/versus-index").then((d) => { if (alive) setData(d); }).catch((e) => {
      if (!alive) return;
      if (e instanceof ApiError && (e.status === 401 || e.status === 403)) router.replace("/login");
      else setError(e.message);
    });
    return () => { alive = false; };
  }, [router]);
  return <main className="wrap">
    <header className="top"><div>
      <h1>Yo contra el S&P 500</h1>
      <p className="muted">Si tus decisiones le ganan al índice, cuáles lo explican y cuánto pudo ser suerte. Describe el pasado: no dice qué comprar ni asegura que se repita.</p>
    </div></header>
    {!data && !error && <Loading label="Comparando con el índice…" rows={[220, 260, 260]} />}
    {error && <p role="alert" className="notice warn">{error}</p>}
    {data && !data.available && <p role="status" className="notice">{data.reason}</p>}
    {data?.available && <>
      <Summary data={data} />
      <Contributors data={data} />
      <Decisions data={data.decisions} />
      <Adjusted data={data.adjusted} reason={data.adjusted_reason} />
      <Blend rows={data.blend} />
    </>}
  </main>;
}
