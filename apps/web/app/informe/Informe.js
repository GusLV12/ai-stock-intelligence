"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { api, ApiError, fmtAge, fmtAmount, fmtDateTime, fmtDay, fmtGain, fmtMoney, fmtQty, fmtSigned, fromPdfNote, notCountedNote, plural, providerLabel } from "../lib/api";
import Icon from "../lib/Icon";
import Loading from "../lib/Loading";
import { ASSET_CLASSES, pct, SECTOR_KINDS } from "../inteligencia/shared";
import "./informe.css";

const SOURCES = {
  dashboard: "/api/v1/portfolio/dashboard?source=report",
  history: "/api/v1/portfolio/history",
  results: "/api/v1/portfolio/results",
  exposure: "/api/v1/portfolio/exposure",
  risk: "/api/v1/portfolio/risk?window_days=365",
  valuations: "/api/v1/valuations/fair-value",
};

function Facts({ items }) {
  return <dl className="report-facts">{items.filter(Boolean).map(([label, value, note]) => (
    <div key={label}><dt>{label}</dt><dd>{value}</dd>{note && <dd className="muted">{note}</dd>}</div>
  ))}</dl>;
}

function Section({ title, result, children }) {
  return <section className="report-section"><h2>{title}</h2>
    {result.error ? <p>No disponible: {result.error}</p> : children(result.data)}
  </section>;
}

/** Lo metido y lo ganado en total, según el libro: la ganancia no realizada no cuenta ventas ni dividendos. */
function moneyFacts(results, cur) {
  if (results.error) return [["Lo que has metido y tu ganancia total", "No disponible", results.error]];
  const found = results.data.by_currency[cur];
  if (!found?.money) return [];
  const { money, totals } = found;
  const extra = Number(money.unrecorded) > 0;
  return [
    ["Has metido", money.invested == null ? "No evaluable" : `${extra ? "≈ " : ""}${fmtMoney(money.invested, cur)}`, money.reason ?? `depósitos menos retiros${extra ? `; ${fmtAmount(money.unrecorded, cur)} son estimados` : ""}`],
    ["Ganancia total", totals.total == null ? "No evaluable" : fmtGain(totals.total, cur), totals.total == null ? "falta algún precio" : `${money.gain_pct != null ? `${fmtSigned(money.gain_pct, "%")} de lo metido; ` : ""}ventas, dividendos y lo no vendido, según tu libro`],
  ];
}

function Totals({ data, results }) {
  const entries = Object.entries(data.totals_by_currency);
  if (!entries.length) return <p>Aún no hay posiciones.</p>;
  return entries.map(([cur, t]) => {
    const mxn = cur === "USD" ? data.fx?.total_value_mxn : null;
    return <Facts key={cur} items={[
      [t.total_value != null ? "Valor total con efectivo" : "Valor de las posiciones", fmtMoney(t.total_value ?? t.market_value, cur), mxn != null && fmtMoney(mxn, "MXN")],
      ...moneyFacts(results, cur),
      ["Costo", fmtAmount(t.cost_basis, cur)],
      ["Ganancia no realizada", fmtGain(t.unrealized_pnl, cur), t.unrealized_pct != null && `${fmtSigned(t.unrealized_pct, "%")} sobre el costo`],
      ["Ganancia realizada", t.realized_pnl == null ? "No disponible" : fmtGain(t.realized_pnl, cur), t.realized_pnl == null && "el reporte de GBM no la incluye"],
      ["Efectivo", t.cash == null ? "Sin reporte" : fmtAmount(t.cash, cur), !t.cash_complete && "incompleto"],
    ]} />;
  });
}

function Performance({ data }) {
  const d = data.documented;
  if (!d || d.reason) return <p>No evaluable{d?.reason ? `: ${d.reason}` : "."}</p>;
  const b = d.benchmark;
  return <>
    <p className="muted">Del {fmtDay(d.from)} al {fmtDay(d.to)}, con los movimientos de tu libro, en {data.currency}.{d.from_pdf && ` ${fromPdfNote(d.from_pdf)}`}{d.not_counted && ` ${notCountedNote(d.not_counted)}`}</p>
    <Facts items={[
      ["Resultado del periodo", fmtGain(d.gain, data.currency), `incluye ${fmtAmount(d.income, data.currency)} de dividendos netos`],
      [d.annualized ? "Anual de tu dinero (XIRR)" : "Rendimiento de tu dinero", d.money_pct == null ? "No evaluable" : fmtSigned(d.money_pct, "%")],
      ["Rendimiento del periodo (TWR)", d.twr_pct == null ? "No evaluable" : fmtSigned(d.twr_pct, "%")],
      b && !b.reason && [`Mismo dinero en ${b.ticker} (S&P 500)`, fmtGain(b.gain, data.currency), b.money_pct != null && `${fmtSigned(b.money_pct, "%")}${d.annualized ? " anual" : ""}`],
    ]} />
    {b?.reason && <p className="muted">{b.reason}</p>}
    {d.monthly && <><h3>Por año</h3><div className="tablewrap"><table>
      <caption className="sr">Resultado por año</caption>
      <thead><tr><th scope="col">Año</th><th scope="col" className="num">Resultado ({data.currency})</th><th scope="col" className="num">Tus acciones</th>{b && !b.reason && <th scope="col" className="num">{b.ticker} (S&amp;P 500)</th>}</tr></thead>
      <tbody>{d.monthly.years.map((y) => <tr key={y.year}><th scope="row">{y.year}</th><td className="num">{fmtGain(y.gain, data.currency)}</td><td className="num">{fmtSigned(y.twr_pct, "%")}</td>{b && !b.reason && <td className="num">{fmtSigned(y.index_pct, "%")}</td>}</tr>)}</tbody>
    </table></div><p className="muted">Rendimiento sin el efecto de tus aportaciones. El primer y el último año solo cuentan los días del periodo.</p></>}
    {d.mxn && <><h3>En pesos</h3><Facts items={[
      ["Resultado en pesos", d.mxn.gain == null ? "No evaluable" : fmtGain(d.mxn.gain, "MXN"), d.mxn.gain == null ? "faltan tipos de cambio" : d.mxn.money_pct != null && `${fmtSigned(d.mxn.money_pct, "%")}${d.annualized ? " anual" : ""}`],
      d.mxn.fx_effect != null && ["De eso, por el tipo de cambio", fmtGain(d.mxn.fx_effect, "MXN")],
      ["Después de la inflación", d.mxn.real_gain == null ? "No evaluable" : fmtGain(d.mxn.real_gain, "MXN"), d.mxn.real_gain == null ? "falta algún INPC o tipo de cambio" : d.mxn.real_money_pct != null && `${fmtSigned(d.mxn.real_money_pct, "%")}${d.annualized ? " anual" : ""}`],
    ]} /></>}
  </>;
}

function Positions({ data }) {
  if (!data.positions.length) return <p>Sin posiciones.</p>;
  return <div className="tablewrap"><table>
    <caption className="sr">Posiciones</caption>
    <thead><tr><th scope="col">Emisora</th><th scope="col" className="num">Títulos</th><th scope="col" className="num">Costo prom.</th><th scope="col" className="num">Precio</th><th scope="col" className="num">Valor</th><th scope="col" className="num">Ganancia</th><th scope="col" className="num">%</th><th scope="col" className="num">Peso</th></tr></thead>
    <tbody>{data.positions.map((p, i) => <tr key={`${p.ticker}-${i}`}>
      <th scope="row">{p.ticker}{p.currency !== "USD" && ` (${p.currency})`}</th><td className="num">{fmtQty(p.quantity)}</td><td className="num">{fmtAmount(p.average_cost, p.currency)}</td><td className="num">{fmtAmount(p.market_price, p.currency)}</td><td className="num">{fmtAmount(p.market_value, p.currency)}</td><td className="num">{fmtGain(p.unrealized_pnl, p.currency)}</td><td className="num">{fmtSigned(p.unrealized_pct)}</td><td className="num">{p.weight_pct == null ? "—" : `${Number(p.weight_pct).toFixed(1)}%`}</td>
    </tr>)}</tbody>
  </table></div>;
}

const shares = (group, names) => Object.entries(group).map(([k, v]) => `${names[k] ?? k} ${pct(v.weight)}`).join(" · ");

function Exposure({ data }) {
  if (!data.evaluable) return <p>{data.note ?? "No evaluable."}</p>;
  const c = data.concentration;
  return <>
    <Facts items={[
      ["Mayor posición", c.largest ? `${c.largest.ticker} ${pct(c.largest.weight)}` : "—"],
      ["Las 5 mayores", pct(c.top5_weight)],
      ["Diversificación", `${Number(c.effective_positions).toFixed(1)} posiciones`, `equivalentes de igual peso, de ${c.position_count}`],
    ]} />
    <p>Por clase: {shares(data.by_asset_class, ASSET_CLASSES)}.</p>
    <p>Por tipo de sector: {shares(data.by_sector_kind, SECTOR_KINDS)}.</p>
    {data.breaches.length > 0 && <p><strong>Límites de tu política incumplidos:</strong> {data.breaches.map((b) => `${b.type === "min_cash" ? "Efectivo mínimo" : ASSET_CLASSES[b.subject] ?? b.subject} ${Number(b.weight_pct).toFixed(1)}% (límite ${Number(b.limit_pct).toFixed(1)}%)`).join("; ")}.</p>}
  </>;
}

function Risk({ data }) {
  const p = data.portfolio;
  if (!data.evaluable || !p) return <p>{data.note ?? "No evaluable: falta historial de precios."}</p>;
  const loss = p.daily_losses;
  return <>
    <Facts items={[
      ["Volatilidad anual", pct(p.annualized_volatility)],
      ["Beta frente al S&P 500", p.beta == null ? "No evaluable" : Number(p.beta).toFixed(2)],
      loss && ["Un día malo (VaR 95%)", fmtMoney(loss.var_95_usd, "USD"), `${pct(loss.var_95)}: 1 de cada 20 días perdió eso o más`],
      loss && ["Promedio de los peores días", fmtMoney(loss.expected_shortfall_95_usd, "USD"), pct(loss.expected_shortfall_95)],
      loss && ["Peor día", pct(loss.worst_day.return), fmtDay(loss.worst_day.date)],
    ]} />
    <p className="muted">Cambios diarios del {fmtDay(p.from)} al {fmtDay(p.to)} aplicados a la cartera de hoy. Describe el pasado; una pérdida futura puede ser mayor.</p>
    {data.warnings.slice(1).map((w) => <p key={w} className="muted">{w}</p>)}
  </>;
}

/** Solo la última de cada emisora (o de cada nombre, si no tiene emisora): la lista ya llega de nueva a vieja. */
function latest(valuations) {
  const seen = new Set();
  return valuations.filter((v) => {
    const key = v.instrument ?? `n:${v.label}`;
    return seen.has(key) ? false : seen.add(key);
  });
}

function Valuations({ data }) {
  const rows = latest(data);
  if (!rows.length) return <p>No hay valuaciones guardadas. Se crean en Fair Value.</p>;
  return <>
    <div className="tablewrap"><table>
      <caption className="sr">Última valuación de cada emisora</caption>
      <thead><tr><th scope="col">Emisora</th><th scope="col">Fecha</th><th scope="col" className="num">Valor central</th><th scope="col" className="num">Precio de ese día</th><th scope="col" className="num">Margen de seguridad</th></tr></thead>
      <tbody>{rows.map((v) => <tr key={v.id}><th scope="row">{v.ticker ?? (v.label || "Sin emisora")}</th><td>{fmtDateTime(v.created_at)}</td><td className="num">{v.evaluable ? fmtMoney(v.central_value, v.currency) : "No evaluable"}</td><td className="num">{fmtMoney(v.market_price, v.currency)}</td><td className="num">{pct(v.margin_of_safety_base)}</td></tr>)}</tbody>
    </table></div>
    <p className="muted">Estimaciones con los supuestos que guardaste ese día; el precio puede haber cambiado.</p>
  </>;
}

function Origins({ data }) {
  const { prices, report, fx } = data;
  return <ul>
    <li>{report ? `Posiciones del reporte de GBM del ${fmtDateTime(report.as_of)}; no incluye movimientos posteriores.` : "Posiciones según el libro contable."}</li>
    {prices.newest_at && <li>Precios de {prices.providers.map(providerLabel).join(", ")}; no son tiempo real. El más antiguo tiene {fmtAge(prices.oldest_age_hours)}.</li>}
    {data.unpriced_positions > 0 && <li>{plural(data.unpriced_positions, "posición", "posiciones")} sin precio: no se suman al valor.</li>}
    {report?.cash_conflict && <li>Los archivos de la misma fecha difieren sobre el efectivo.</li>}
    {report?.omitted?.length > 0 && <li>Filas del reporte que quedaron fuera: {report.omitted.join("; ")}.</li>}
    {fx && <li>{fx.pair} {fx.rate}, {providerLabel(fx.provider)}, {fmtDateTime(fx.observed_at)}; es una referencia, no el de tu broker.</li>}
    <li>{report ? "Los costos son los aproximados del reporte de GBM. No es ganancia fiscal ni asesoría de inversión." : data.disclaimer}</li>
  </ul>;
}

/** Portafolio, valuaciones y riesgos en un documento legible. El PDF lo genera el navegador al imprimir. */
export default function Informe() {
  const router = useRouter();
  const [report, setReport] = useState(null);

  useEffect(() => {
    let alive = true;
    const keys = Object.keys(SOURCES);
    Promise.allSettled(keys.map((k) => api(SOURCES[k]))).then((results) => {
      if (!alive) return;
      if (results.some((r) => r.reason instanceof ApiError && (r.reason.status === 401 || r.reason.status === 403))) {
        router.replace("/login");
        return;
      }
      // Una sección que falla lo dice en el informe; no desaparece ni impide ver las demás.
      setReport({ at: new Date(), ...Object.fromEntries(results.map((r, i) => [keys[i], r.status === "fulfilled" ? { data: r.value } : { error: r.reason.message }])) });
    });
    return () => { alive = false; };
  }, [router]);

  function print() {
    const title = document.title;
    const day = new Intl.DateTimeFormat("sv-SE").format(report.at); // AAAA-MM-DD, en la hora local
    document.title = `Informe de cartera ${day}`; // el navegador lo propone como nombre del archivo
    window.print();
    document.title = title;
  }

  return <main className="wrap report-page">
    <header className="top">
      <div><h1>Informe de cartera</h1>
        <p className="muted">{report ? `Generado: ${fmtDateTime(report.at)} · ` : ""}No es asesoría de inversión</p></div>
      <div className="report-actions">
        <button type="button" disabled={!report} onClick={print}><Icon name="print" /> Guardar como PDF</button>
        <Link className="btn ghost" href="/">Volver al portafolio</Link>
      </div>
    </header>
    <p className="muted small report-help">Se abre el cuadro de impresión: en «Destino» elige «Guardar como PDF». El archivo contiene tus posiciones; compártelo solo con quien quieras que las vea.</p>
    {!report ? <Loading rows={[200, 320, 200]} /> : <article className="card report">
      <Section title="Resumen" result={report.dashboard}>{(d) => <Totals data={d} results={report.results} />}</Section>
      <Section title="Rendimiento de tus acciones" result={report.history}>{(d) => <Performance data={d} />}</Section>
      <Section title="Posiciones" result={report.dashboard}>{(d) => <Positions data={d} />}</Section>
      <Section title="Exposición" result={report.exposure}>{(d) => <Exposure data={d} />}</Section>
      <Section title="Riesgo del último año" result={report.risk}>{(d) => <Risk data={d} />}</Section>
      <Section title="Valuaciones guardadas" result={report.valuations}>{(d) => <Valuations data={d} />}</Section>
      <Section title="Fuentes y límites" result={report.dashboard}>{(d) => <Origins data={d} />}</Section>
    </article>}
  </main>;
}
