"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { createChart, LineSeries } from "lightweight-charts";
import { api, ApiError, basisLabel, fmtAmount, fmtDateTime, fmtDay, fmtGain, fmtMoney, fmtNumber, fmtQty, fmtSigned, providerLabel, signClass } from "../lib/api";
import { chartOptions, chartPalette } from "../lib/chartTheme";
import { useResolvedTheme } from "../lib/theme";
import Icon from "../lib/Icon";
import Decision from "./Decision";
import PriceAlerts from "./PriceAlerts";
import Loading from "../lib/Loading";
import Value, { KeepSigns } from "../lib/Value";
import { feeText, RangeBar, recoverText } from "../PriceRange";

const OPERATIONS = { BUY: "Compra", SELL: "Venta" };
const ORIGINS = { MANUAL: "Captura manual", IMPORT: "Importación", SNAPSHOT: "Estimado desde el reporte", OPENING: "Saldo de apertura", PDF_COVERED: "PDF anterior a la apertura" };
const METRICS = [["pe", "P/E"], ["ps", "P/S"], ["p_b", "P/B"], ["p_fcf", "P/FCF"], ["ev_ebitda", "EV/EBITDA"], ["net_debt_ebitda", "Deuda neta/EBITDA"], ["roe", "ROE (%)"], ["net_margin", "Margen neto (%)"]];
const MONEY_ROWS = ["revenue", "net_income", "free_cash_flow", "net_debt"];

/** Los últimos ejercicios de la empresa, en la moneda en que informa. */
function Financials({ rows }) {
  if (!rows?.length) return null;
  // En monedas como el yen los millones no caben en un celular.
  const huge = rows.some((r) => MONEY_ROWS.some((key) => Math.abs(Number(r[key])) >= 1e12));
  const digits = huge ? 1 : 0;
  const short = (value) => (value == null ? "—" : (Number(value) / (huge ? 1e9 : 1e6)).toLocaleString("es-MX", { minimumFractionDigits: digits, maximumFractionDigits: digits }));
  const mixed = new Set(rows.map((r) => r.currency)).size > 1;
  return <section className="card financials" aria-labelledby="sheet-financials">
    <h2 id="sheet-financials">Resultados de la empresa</h2>
    <div className="tablewrap"><table>
      <caption className="sr">Resultados anuales de la empresa</caption>
      <thead><tr><th scope="col">Año</th><th scope="col" className="num">Ingresos</th><th scope="col" className="num">Utilidad neta</th><th scope="col" className="num">Flujo libre</th><th scope="col" className="num">Deuda neta</th></tr></thead>
      <tbody>{rows.map((r) => <tr key={r.fiscal_year}><th scope="row">{r.fiscal_year}{mixed && ` (${r.currency})`}</th>
        {MONEY_ROWS.map((key) => <td key={key} className={`num ${Number(r[key]) < 0 && key !== "net_debt" ? "neg" : ""}`}>{short(r[key])}</td>)}</tr>)}</tbody>
    </table></div>
    <p className="muted small">{huge ? "Miles de millones" : "Millones"} de {mixed ? "cada moneda" : rows[0].currency}. El último ejercicio cerró el {fmtDay(rows[0].period_end)}; fuente: {[...new Set(rows.map((r) => providerLabel(r.source)))].join(", ")}. Deuda neta negativa: tiene más efectivo que deuda. «—»: el dato falta.</p>
  </section>;
}

const QUALITY = [["operating_margin", "Margen"], ["roic", "ROIC"], ["cash_conversion", "Efectivo"], ["dilution", "Acciones"]];

/** Qué tan bueno es el negocio, por ejercicio. Sin ningún dato no ocupa espacio. */
function Quality({ rows }) {
  if (!rows?.some((r) => QUALITY.some(([key]) => r[key] != null))) return null;
  const years = rows[0].debt_years;
  const debt = years == null ? null : Number(years) === 0 ? "tenía más efectivo que deuda."
    : `tardaría ${Number(years).toFixed(1)} años en pagarla con todo lo que genera al operar (EBITDA), después de usar su efectivo.`;
  const percent = (value, sign) => (value == null ? "—" : `${sign && Number(value) > 0 ? "+" : ""}${(Number(value) * 100).toFixed(1)}%`);
  return <section className="card financials" aria-labelledby="sheet-quality">
    <h2 id="sheet-quality">Calidad del negocio</h2>
    <div className="tablewrap"><table>
      <caption className="sr">Calidad del negocio por año</caption>
      <thead><tr><th scope="col">Año</th>{QUALITY.map(([key, label]) => <th key={key} scope="col" className="num">{label}</th>)}</tr></thead>
      <tbody>{rows.map((r) => <tr key={r.fiscal_year}><th scope="row">{r.fiscal_year}</th>
        {QUALITY.map(([key]) => <td key={key} className="num">{percent(r[key], key === "dilution")}</td>)}</tr>)}</tbody>
    </table></div>
    <ul className="muted small">
      <li><strong>Margen:</strong> lo que queda de cada venta después de operar.</li>
      <li><strong>ROIC:</strong> lo que gana al año, después de un impuesto supuesto de 21 %, por lo invertido en el negocio.</li>
      <li><strong>Efectivo:</strong> qué parte de la utilidad entró como dinero; muy por debajo de 100 % conviene revisarla.</li>
      <li><strong>Acciones:</strong> cuánto cambió su número. Si sube, tu parte de la empresa baja; si baja, recompró.</li>
      {debt && <li><strong>Deuda en {rows[0].fiscal_year}:</strong> {debt}</li>}
      {rows[0].current_ratio != null && <li><strong>Pagos a un año:</strong> tenía {Number(rows[0].current_ratio).toFixed(2)} en activos de corto plazo por cada 1.00 que vencía.</li>}
    </ul>
  </section>;
}

const STATUS = { OPEN: "Abierta", CONFIRMED: "Confirmada", INVALIDATED: "Invalidada", CLOSED: "Cerrada" };

function PriceChart({ candles }) {
  const theme = useResolvedTheme();
  const ref = useRef(null);
  useEffect(() => {
    const box = ref.current;
    const p = chartPalette();
    // Gráfico fijo: la rueda del ratón debe desplazar la página, no acercar la serie.
    const chart = createChart(box, { ...chartOptions(p, 260), width: box.clientWidth, handleScroll: false, handleScale: false });
    chart.addSeries(LineSeries, { color: p.a, lineWidth: 2 }).setData(candles.map((c) => ({ time: c.time, value: c.close })));
    chart.timeScale().fitContent();
    const observer = new ResizeObserver(() => { chart.applyOptions({ width: box.clientWidth }); chart.timeScale().fitContent(); });
    observer.observe(box);
    return () => { observer.disconnect(); chart.remove(); };
  }, [candles, theme]);
  return <div ref={ref} className="chartbox" role="img" aria-label="Precio de cierre del último año" />;
}

function History({ ticker, instrumentId }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let alive = true;
    api(`/api/v1/technical/analyze?ticker=${encodeURIComponent(ticker)}&instrument_id=${instrumentId}&days=252`)
      .then((d) => { if (alive) setData(d); })
      .catch((e) => { if (alive) setError(e.message); });
    return () => { alive = false; };
  }, [ticker, instrumentId]);
  const fired = data?.signals?.filter((s) => s.fired) ?? [];
  return <section className="card" aria-labelledby="sheet-chart">
    <h2 id="sheet-chart">Precio y señales</h2>
    {error && <p className="notice warn">{error}</p>}
    {!data && !error && <Loading rows={[320]} />}
    {data && !data.evaluable && <p className="muted">{data.note}</p>}
    {data?.evaluable && <>
      <PriceChart candles={data.candles} />
      <p className="muted small">Cierres diarios de {providerLabel(data.freshness.provider)}; última vela del {fmtDay(data.freshness.last_bar)}{data.freshness.stale ? " (atrasada)" : ""}.</p>
      <p>{fired.length ? `Señales activas: ${fired.map((s) => s.name).join(", ")}.` : "Sin señales activas en la última vela."}</p>
    </>}
    <p className="muted small">Indicadores reproducibles; no son predicciones. <Link href="/tecnico">Abrir Técnico</Link></p>
  </section>;
}

function Performance({ data }) {
  const cell = (value, extra) => <td className={`num ${signClass(value)}`}>{value == null ? "—" : <Value>{fmtSigned(value, "%")}</Value>}{extra}</td>;
  return <section className="card data-table" aria-labelledby="sheet-performance">
    <h2 id="sheet-performance">Rendimiento</h2>
    {data.reason ? <p className="muted">{data.reason}</p> : <>
      <div className="tablewrap"><table><caption className="sr">Rendimiento por periodo, con y sin dividendos</caption>
        <thead><tr><th scope="col">Periodo</th><th scope="col" className="num col-wide">Solo precio</th><th scope="col" className="num">Con dividendos</th><th scope="col" className="num">Por año</th>{data.index && <th scope="col" className="num">S&P 500<span className="col-wide"> ({data.index})</span></th>}</tr></thead>
        <tbody>{data.rows.map((r) => <tr key={r.label}><th scope="row">{r.label}<small className="src">desde el {fmtDay(r.from)}</small></th><td className={`num col-wide ${signClass(r.price_pct)}`}><Value>{fmtSigned(r.price_pct, "%")}</Value></td>{cell(r.total_pct, <small className="src col-narrow">Solo precio {fmtSigned(r.price_pct, "%")}</small>)}{cell(r.annual_pct)}{data.index && cell(r.index_pct)}</tr>)}</tbody>
      </table></div>
      {data.missing.length > 0 && <p className="muted small">Sin historial suficiente para: {data.missing.join(", ")}. Hay cierres desde el {fmtDay(data.since)}.</p>}
      <p className="muted small">Hasta el {fmtDay(data.as_of)}, con cierres de {providerLabel(data.provider)}. «Con dividendos» los reinvierte el día ex-dividendo, antes de impuestos{data.index ? `; el S&P 500 se mide con ${data.index} y también los incluye` : ""}. «Por año» solo aparece en periodos de más de uno. Es lo que hizo la acción, no tu ganancia, y no predice lo que hará.</p></>}
  </section>;
}

/** Agrega o quita la emisora de «En seguimiento». */
function Follow({ instrumentId, ticker, initial }) {
  const [on, setOn] = useState(initial);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function toggle() {
    setBusy(true); setError("");
    try {
      if (on) await api(`/api/v1/technical/watchlist/${instrumentId}`, { method: "DELETE" });
      else await api("/api/v1/technical/watchlist", { method: "POST", body: { instrument_id: instrumentId } });
      setOn(!on);
    } catch (err) { setError(err.message); }
    finally { setBusy(false); }
  }
  return <div>
    <button type="button" className="ghost" disabled={busy} aria-pressed={on} aria-label={`Seguir ${ticker}`} onClick={toggle}><Icon name="star" filled={on} /> {on ? "Siguiendo" : "Seguir"}</button>
    {error && <p role="alert" className="error">{error}</p>}
  </div>;
}

function Range({ data: r }) {
  if (r.reason && r.break_even == null) return null;
  return <section className="card" aria-labelledby="sheet-range">
    <h2 id="sheet-range">Dónde está el precio</h2>
    <dl className="sales-breakdown">
      {!r.reason && <>
        <div><dt>Máximo de 52 semanas</dt><dd>{fmtAmount(r.high, r.currency)} <small className="muted">{fmtDay(r.high_date)}</small></dd></div>
        <div><dt>Mínimo de 52 semanas</dt><dd>{fmtAmount(r.low, r.currency)} <small className="muted">{fmtDay(r.low_date)}</small></dd></div>
        <div><dt>Desde el máximo</dt><dd>{fmtSigned(r.from_high_pct, "%")}<RangeBar place={r.place_pct} /></dd></div>
      </>}
      {r.break_even != null && <div><dt>Recuperas tu costo en</dt><dd>{fmtAmount(r.break_even, r.currency)} <small className="muted">{recoverText(r)}</small></dd></div>}
    </dl>
    <p className="muted small">
      {r.reason ? `Sin rango de 52 semanas: ${r.reason}. ` : `Con precios de cierre de ${providerLabel(r.provider)}. `}
      {!r.reason && !r.complete && `El historial empieza el ${fmtDay(r.since)}: son menos de 52 semanas. `}
      {r.break_even != null && `Recuperas tu costo ${feeText(r)}; no incluye impuestos ni el cambio a pesos. `}
      Describe el pasado; no dice a dónde irá el precio.</p>
  </section>;
}

function Comparables({ ticker, own, data }) {
  const usable = data.rows.filter((r) => !r.reason);
  const missing = data.rows.filter((r) => r.reason);
  const cells = (row) => METRICS.map(([key]) => <td key={key} className="num">{row[key] == null ? "—" : fmtNumber(row[key])}</td>);
  return <section className="card" aria-labelledby="sheet-peers">
    <h2 id="sheet-peers">Comparables</h2>
    {!data.group && <p className="muted">La app no tiene agrupada esta emisora con otras parecidas.</p>}
    {data.group && !data.rows.length && <p className="muted">Giro: {data.group}. No hay otras emisoras de este giro en tu catálogo.</p>}
    {usable.length > 0 && <div className="tablewrap"><table><caption className="sr">Múltiplos de emisoras parecidas a {ticker}</caption>
      <thead><tr><th>Emisora</th><th>Periodo</th>{METRICS.map(([key, label]) => <th key={key} className="num">{label}</th>)}</tr></thead>
      <tbody>
        {!own.reason && <tr><td><strong>{ticker}</strong></td><td>{basisLabel(own.recent)}</td>{cells(own.recent)}</tr>}
        {usable.map((r) => <tr key={r.instrument_id}><td><Link href={`/accion/${encodeURIComponent(r.ticker)}`}>{r.ticker}</Link></td><td>{basisLabel(r.recent)}{r.recent.basis === "YEAR" && r.stale ? " · atrasado" : ""}</td>{cells(r.recent)}</tr>)}
        {Object.values(data.median_recent).some((v) => v != null) && <tr><td colSpan={2}>Mediana sin {ticker}</td>{cells(data.median_recent)}</tr>}
      </tbody></table></div>}
    {missing.length > 0 && <p className="muted small">Sin múltiplos: {missing.map((r) => `${r.ticker} (${r.reason.replace(/\.$/, "").toLowerCase()})`).join(", ")}.</p>}
    {data.group && data.rows.length > 0 && <p className="muted small">Giro: {data.group}, agrupación propia de la app. Solo compara emisoras de tu catálogo; la mediana necesita al menos {data.min_for_median} datos. Un múltiplo más bajo no significa que esté barata.</p>}
  </section>;
}

export default function Ficha({ ticker }) {
  const router = useRouter();
  const [state, setState] = useState({ status: "loading" });
  useEffect(() => {
    let alive = true;
    api(`/api/v1/research/sheet?ticker=${encodeURIComponent(ticker)}`)
      .then((data) => { if (alive) setState({ status: "ready", data }); })
      .catch((error) => {
        if (!alive) return;
        if (error instanceof ApiError && (error.status === 401 || error.status === 403)) router.replace("/login");
        else setState({ status: "error", message: error.message });
      });
    return () => { alive = false; };
  }, [ticker, router]);

  if (state.status !== "ready") {
    return <main className="wrap"><h1>{ticker}</h1>
      {state.status === "loading" ? <Loading rows={[260, 380, 200]} /> : <p role="alert" className="error">{state.message}</p>}
      <p><Link href="/">Volver al portafolio</Link></p></main>;
  }
  const d = state.data;
  const held = d.position.held;
  const multiples = d.multiples;
  return <main className="wrap stack">
    <header className="top"><div><h1>{d.ticker}</h1>
      <p className="muted">{d.name === d.ticker ? "" : `${d.name} · `}{d.price ? `${fmtMoney(d.price.value, d.price.currency)} al ${fmtDay(d.price.date)} (${providerLabel(d.price.provider)})` : "Sin precio guardado"}</p></div><Follow key={d.instrument_id} instrumentId={d.instrument_id} ticker={d.ticker} initial={d.watched} /></header>

    <section className="card" aria-labelledby="sheet-position">
      <h2 id="sheet-position">Tu posición</h2>
      {held ? <dl className="sales-breakdown">
        <div><dt>Títulos</dt><dd>{fmtQty(held.quantity)}</dd></div>
        <div><dt>Costo promedio</dt><dd>{fmtAmount(held.average_cost, held.currency)}</dd></div>
        <div><dt>Valor</dt><dd>{fmtAmount(held.market_value, held.currency)}</dd></div>
        <div><dt>Ganancia no realizada</dt><dd className={signClass(held.unrealized_pnl)}><Value>{fmtGain(held.unrealized_pnl, held.currency)}</Value> ({fmtSigned(held.unrealized_pct, "%")})</dd></div>
        <div><dt>Peso</dt><dd>{held.weight_pct == null ? "—" : `${held.weight_pct}%`}</dd></div>
      </dl> : <p className="muted">No tienes esta emisora.</p>}
      <p className="muted small">{d.position.source === "reporte" ? `Según tu reporte de GBM: ${fmtDateTime(d.position.as_of)}` : "Según tu libro contable"}</p>
    </section>

    {d.result && <section className="card" aria-labelledby="sheet-result">
      <h2 id="sheet-result">Lo que has ganado</h2>
      <dl className="sales-breakdown">
        <div><dt>Total</dt><dd className={signClass(d.result.total)}><Value>{fmtGain(d.result.total, d.result.currency)}</Value> ({fmtSigned(d.result.total_pct, "%")})</dd></div>
        <div><dt>En ventas</dt><dd>{fmtGain(d.result.realized, d.result.currency)}</dd></div>
        {d.result.held && <div><dt>Sin vender</dt><dd>{fmtGain(d.result.unrealized, d.result.currency)}</dd></div>}
        <div><dt>Dividendos netos</dt><dd>{fmtGain(d.result.dividends, d.result.currency)}</dd></div>
        {d.result.versus != null && <div><dt>Frente al S&P 500</dt><dd className={signClass(d.result.versus)}><Value>{fmtGain(d.result.versus, d.result.currency)}</Value>
          <small className="src"><KeepSigns>{`al ${fmtDay(d.result.fund_at)}: tú ${fmtGain(d.result.compared, d.result.currency)}; ${d.result.fund} ${fmtGain(d.result.index, d.result.currency)}`}</KeepSigns></small></dd></div>}
        <div><dt>Todo lo que compraste</dt><dd>{fmtAmount(d.result.bought, d.result.currency)}</dd></div>
      </dl>
      <p className="muted small">Según tu libro contable, con comisiones; el porcentaje es sobre todo lo que compraste. No es tu ganancia fiscal.{d.result.total == null && " Sin precio guardado no hay total."}{d.result.estimated && " Incluye compras o ventas estimadas."}</p>
    </section>}

    <Decision key={`decision-${d.instrument_id}`} data={d} />

    {d.range && <Range data={d.range} />}

    <PriceAlerts key={d.instrument_id} ticker={d.ticker} instrumentId={d.instrument_id} price={d.price} breakEven={d.range?.break_even} initial={d.alerts} />

    <History ticker={d.ticker} instrumentId={d.instrument_id} />

    <Performance data={d.performance} />

    <section className="card" aria-labelledby="sheet-multiples">
      <h2 id="sheet-multiples">Múltiplos</h2>
      {multiples.reason ? <p className="muted">{multiples.reason}</p> : <>
        <dl className="sales-breakdown">{METRICS.map(([key, label]) => <div key={key}><dt>{label}</dt><dd>{multiples.recent[key] == null ? "—" : fmtNumber(multiples.recent[key])}</dd></div>)}</dl>
        {multiples.recent.basis === "TTM"
          ? <p className="muted small">Con los últimos 12 meses, al {fmtDay(multiples.recent.period_end)}, y su balance del {fmtDay(multiples.recent.balance_end)}; fuente {providerLabel(multiples.recent.source)}.{multiples.pe != null && ` Con su ejercicio ${multiples.fiscal_year}, cerrado el ${fmtDay(multiples.period_end)}, el P/E es ${fmtNumber(multiples.pe)}.`}</p>
          : <p className="muted small">Ejercicio {multiples.fiscal_year}, fuente {providerLabel(multiples.source)}{multiples.stale ? "; informe atrasado" : ""}.</p>}
        {multiples.note && <p className="muted small">{multiples.note}</p>}
        <p><Link href={`/calculadoras?ticker=${encodeURIComponent(d.ticker)}`}>Calcular cuánto podría rendir, con tus supuestos</Link></p></>}
    </section>

    <Financials rows={d.financials} />
    <Quality rows={d.financials} />

    <Comparables ticker={d.ticker} own={multiples} data={d.comparables} />

    <section className="card" aria-labelledby="sheet-valuations">
      <h2 id="sheet-valuations">Valuaciones y tesis</h2>
      {d.valuations.length ? <ul className="pending-list">{d.valuations.map((v) => <li key={v.id}>{v.label || v.method} · {fmtDateTime(v.created_at)}: {v.evaluable ? `valor central ${fmtMoney(v.central_value, v.currency)}` : "no evaluable"}</li>)}</ul> : <p className="muted">Sin valuaciones guardadas. <Link href="/fair-value">Crear una en Fair Value</Link></p>}
      {d.theses.length ? <ul className="pending-list">{d.theses.map((t) => <li key={t.id}>{t.title} · {STATUS[t.status] ?? t.status}</li>)}</ul> : <p className="muted">Sin tesis escrita. <Link href="/inteligencia">Escribirla en Inteligencia</Link></p>}
    </section>

    <section className="card" aria-labelledby="sheet-movements">
      <h2 id="sheet-movements">Tus movimientos</h2>
      {d.movements.length ? <div className="tablewrap"><table><caption className="sr">Compras y ventas de {d.ticker}</caption>
        <thead><tr><th>Fecha</th><th>Movimiento</th><th className="num">Títulos</th><th className="num">Precio</th><th>Origen</th></tr></thead>
        <tbody>{d.movements.map((m, i) => <tr key={i}><td>{fmtDateTime(m.date)}</td><td>{OPERATIONS[m.operation] ?? m.operation}</td><td className="num">{fmtQty(m.quantity)}</td><td className="num">{fmtMoney(m.price, m.currency)}</td><td>{ORIGINS[m.origin] ?? m.origin}</td></tr>)}</tbody>
      </table></div> : <p className="muted">Sin movimientos registrados.</p>}
      {d.movements_total > d.movements.length && <p className="muted small">Se muestran los {d.movements.length} más recientes de {d.movements_total}. <Link href="/movimientos">Ver todos</Link></p>}
    </section>
  </main>;
}
