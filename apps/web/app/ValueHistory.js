"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { createChart, LineSeries } from "lightweight-charts";
import { api, fmtAmount, fmtDay, fmtGain, fmtSigned, fromPdfNote, notCountedNote, plural, signClass } from "./lib/api";
import Value from "./lib/Value";
import MonthlyResults from "./MonthlyResults";
import { chartOptions, chartPalette } from "./lib/chartTheme";
import { useResolvedTheme } from "./lib/theme";

const percent = (v) => fmtSigned(v, "%");
const monthName = new Intl.DateTimeFormat("es-MX", { month: "long", year: "numeric", timeZone: "UTC" });

/** Días hábiles vacíos entre el periodo calculado y los reportes: sin ellos, semanas sin dato se verían como un día. */
function calendar(documented, reports) {
  const first = documented.to ?? reports[0]?.date;
  const last = reports[reports.length - 1]?.date;
  const days = [];
  if (!first || !last) return days;
  for (let t = Date.parse(first) + 86_400_000; t <= Date.parse(last); t += 86_400_000) {
    const date = new Date(t);
    if (date.getUTCDay() % 6) days.push(date.toISOString().slice(0, 10));
  }
  return days;
}

function Chart({ documented, reports }) {
  const theme = useResolvedTheme();
  const ref = useRef(null);
  useEffect(() => {
    const box = ref.current;
    if (!box) return undefined;
    const p = chartPalette();
    const chart = createChart(box, { ...chartOptions(p, 260), width: box.clientWidth });
    const add = (rows, key, options) => {
      if (rows.length) chart.addSeries(LineSeries, { lineWidth: 2, priceLineVisible: false, ...options }).setData(rows.map((r) => ({ time: r.date, value: Number(r[key]) })));
    };
    add(documented.points ?? [], "value", { color: p.a, title: "Valor" });
    add(documented.points ?? [], "invested", { color: p.c, lineWidth: 1, title: "Aportado" });
    add(documented.benchmark?.points ?? [], "value", { color: p.muted, lineWidth: 2, lineStyle: 2, title: documented.benchmark?.ticker });
    const byDate = new Map(calendar(documented, reports).map((date) => [date, { time: date }]));
    for (const r of reports) byDate.set(r.date, { time: r.date, value: Number(r.value) });
    if (reports.length) {
      chart.addSeries(LineSeries, { color: p.b, lineWidth: 2, lineStyle: 1, pointMarkersVisible: true, priceLineVisible: false, title: "GBM" })
        .setData([...byDate.values()].sort((a, b) => (a.time < b.time ? -1 : 1)));
    }
    chart.timeScale().fitContent();
    const observer = new ResizeObserver(() => { chart.applyOptions({ width: box.clientWidth }); chart.timeScale().fitContent(); });
    observer.observe(box);
    return () => { observer.disconnect(); chart.remove(); };
  }, [documented, reports, theme]);
  return <div ref={ref} className="chartbox" role="img" aria-label="Evolución del valor de tus acciones" />;
}

/** El mismo resultado para quien gasta en pesos: con el tipo de cambio de cada día y después de la inflación. */
function Pesos({ data, annualized, onData }) {
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const missing = [
    data.missing_fix.length > 0 && `el tipo de cambio de ${plural(data.missing_fix.length, "día", "días")}`,
    data.missing_inpc.length > 0 && `el INPC de ${data.missing_inpc.map((m) => monthName.format(new Date(`${m}T00:00:00Z`))).join(", ")}`,
  ].filter(Boolean).join(" y ");
  async function fetchMissing() {
    setBusy(true); setMessage("");
    try {
      const fresh = await api("/api/v1/portfolio/history", { method: "POST" });
      onData(fresh);
      if (fresh.fetch_reason) setMessage(fresh.fetch_reason);
    } catch (e) { setMessage(e.message); }
    setBusy(false);
  }
  const yearly = (value) => value != null && `${percent(value)}${annualized ? " anual (XIRR)" : " del periodo (XIRR)"}`;
  return <div className="value-pesos">
    <h3>En pesos</h3>
    {data.gain != null && <dl>
      <div><dt className="muted small">Resultado en pesos</dt><dd className={signClass(data.gain)}><Value>{fmtGain(data.gain, "MXN")}</Value></dd><dd className="muted small">{yearly(data.money_pct)}</dd></div>
      <div><dt className="muted small">De eso, por el tipo de cambio</dt><dd className={signClass(data.fx_effect)}><Value>{fmtGain(data.fx_effect, "MXN")}</Value></dd><dd className="muted small">el resto lo hicieron tus acciones</dd></div>
      {data.real_gain != null && <div><dt className="muted small">Después de la inflación</dt><dd className={signClass(data.real_gain)}><Value>{fmtGain(data.real_gain, "MXN")}</Value></dd><dd className="muted small">{yearly(data.real_money_pct)}</dd></div>}
    </dl>}
    {missing && <p className="muted small">Falta {missing}. El INPC de un mes se publica hacia el día 10 del siguiente. <button type="button" className="ghost" disabled={busy} onClick={fetchMissing}>{busy ? "Consultando Banxico…" : "Traer de Banxico"}</button></p>}
    {message && <p className="notice warn" role="status">{message}</p>}
    <p className="muted small">
      Cada movimiento va al FIX de Banxico de su día, que no es el tipo de cambio de tu broker.
      {data.inflation_pct != null && ` La inflación de México en el periodo fue de ${Number(data.inflation_pct).toFixed(2)}%; cada peso se ajusta desde el mes en que lo pusiste.`} No es tu ganancia fiscal.
    </p>
  </div>;
}

/** Valor de las acciones en el tiempo y rendimiento del periodo que respaldan tus documentos. */
export default function ValueHistory({ currency }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let alive = true;
    api("/api/v1/portfolio/history")
      .then((d) => { if (alive) setData(d); })
      .catch((e) => { if (alive) setError(e.message); });
    return () => { alive = false; };
  }, []);
  if (error) return <p className="notice warn" role="status">No se pudo cargar la evolución: {error}</p>;
  if (!data?.available || data.currency !== currency) return null;
  const { documented: doc, reports } = data;
  if (!doc.points && !reports.length) return null;
  const index = doc.benchmark;
  const last = reports[reports.length - 1];
  const single = !doc.points && reports.length === 1; // un punto no es una evolución: se da la cifra, sin gráfico
  return (
    <section className="card value-history" aria-labelledby="value-history-title">
      <div>
        <h2 id="value-history-title">Evolución de tus acciones</h2>
        <p className="muted small">
          {doc.points
            ? `Del ${fmtDay(doc.from)} al ${fmtDay(doc.to)}, calculado con tu libro y los cierres diarios. Después solo hay los totales de tus reportes de GBM. `
            : `${doc.reason} ${single ? "Con otro reporte de GBM también se podrá dibujar. " : "Se muestran los totales de tus reportes de GBM. "}`}
          En {currency}, sin efectivo.
          {doc.split_adjusted && ` Los títulos de ${doc.split_adjusted} se ajustaron por un split posterior, deducido de tus precios.`}
          {doc.from_pdf && ` ${fromPdfNote(doc.from_pdf)}`}
        </p>
        {doc.not_counted && <p className="notice warn">{notCountedNote(doc.not_counted)} Revísalas en <Link href="/efectivo">Cuadre de efectivo</Link>.</p>}
      </div>
      {doc.points && (
        <dl>
          <div><dt className="muted small">Rendimiento del periodo (TWR)</dt><dd className={signClass(doc.twr_pct)}><Value>{percent(doc.twr_pct)}</Value></dd><dd className="muted small">sin el efecto de tus aportaciones</dd></div>
          <div><dt className="muted small">{doc.annualized ? "Anual de tu dinero (XIRR)" : "Rendimiento de tu dinero (XIRR)"}</dt><dd className={signClass(doc.money_pct)}><Value>{percent(doc.money_pct)}</Value></dd><dd className="muted small">{doc.annualized ? "promedio por año" : "del periodo, sin anualizar"}</dd></div>
          <div><dt className="muted small">Resultado del periodo</dt><dd className={signClass(doc.gain)}><Value>{fmtGain(doc.gain, currency)}</Value></dd><dd className="muted small">incluye {fmtAmount(doc.income, currency)} de dividendos netos</dd></div>
          {index?.points && <div><dt className="muted small">Mismo dinero en {index.ticker} (S&amp;P 500)</dt><dd className={signClass(index.gain)}><Value>{fmtGain(index.gain, currency)}</Value></dd><dd className="muted small">{Number(index.difference) === 0 ? "igual que tus acciones" : `tus acciones: ${fmtAmount(Math.abs(index.difference), currency)} ${Number(index.difference) > 0 ? "más" : "menos"}`}{index.money_pct != null && ` · XIRR ${percent(index.money_pct)}`}</dd></div>}
        </dl>
      )}
      {single && <dl><div><dt className="muted small">Único reporte de GBM</dt><dd>{fmtAmount(last.value, currency)}</dd><dd className="muted small">al {fmtDay(last.date)}</dd></div></dl>}
      {!single && <><Chart documented={doc} reports={reports} />
      <p className="muted small">
        {doc.points && `Valor: de ${fmtAmount(doc.start_value, currency)} a ${fmtAmount(doc.end_value, currency)}. Aportado: el valor inicial más lo comprado (${fmtAmount(doc.bought, currency)}) menos lo vendido (${fmtAmount(doc.sold, currency)}). `}
        {index?.points && `${index.ticker}: aporta lo mismo cada día y retira la misma proporción, con sus dividendos reinvertidos antes de impuestos; su TWR es ${percent(index.twr_pct)}. `}
        {index?.reason && `${index.reason} `}
        {last && `Último reporte de GBM: ${fmtAmount(last.value, currency)} el ${fmtDay(last.date)}.`}
      </p></>}
      {doc.monthly && <MonthlyResults data={doc.monthly} from={doc.from} to={doc.to} currency={currency} ticker={index?.points && index.ticker} />}
      {doc.mxn && <Pesos data={doc.mxn} annualized={doc.annualized} onData={setData} />}
    </section>
  );
}
