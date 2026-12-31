"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { motion, useReducedMotion } from "motion/react";
import { api, apiDownloadGet, ApiError, fmtAmount, fmtGain, fmtMoney, signClass } from "../lib/api";
import CostoPromedio from "./CostoPromedio";
import SalesImport from "./SalesImport";
import SalesReview from "./SalesReview";
import DividendTax from "./DividendTax";
import TaxClasses from "./TaxClasses";
import TaxYears from "./TaxYears";
import YearEnd from "./YearEnd";
import Icon from "../lib/Icon";
import Loading from "../lib/Loading";
import Value from "../lib/Value";

const THIS_YEAR = Number(new Intl.DateTimeFormat("en-US", { year: "numeric", timeZone: "America/Mexico_City" }).format(new Date()));
const YEARS = Array.from({ length: 6 }, (_, i) => THIS_YEAR - i);
const mxDate = (date) => new Date(date).toLocaleDateString("es-MX", { timeZone: "America/Mexico_City", year: "numeric", month: "short", day: "numeric" });
const quantityText = (value) => String(value).replace(/(\.\d*?)0+$/, "$1").replace(/\.$/, "");

const mxn = (value) => (value == null ? "—" : fmtMoney(value, "MXN"));

function PesoSummary({ totals, busy, message, fetchRates }) {
  return <section className="card sales-mxn" aria-labelledby="sales-mxn-title">
    <div className="sales-section-head"><div><h2 id="sales-mxn-title">En pesos, de referencia</h2>
      <p className="muted small">Cada operación del libro al FIX de Banxico de su fecha, con costo FIFO. No es ganancia fiscal: falta el costo promedio actualizado y el tipo de cambio que marca el Código Fiscal.</p></div>
      {totals.missing_rates > 0 && <button type="button" onClick={fetchRates} disabled={busy}>{busy ? "Consultando Banxico…" : "Traer tipos de cambio"}</button>}</div>
    {message && <p className="notice warn" role="status">{message}</p>}
    {totals.missing_rates > 0 && <p className="muted small">Faltan tipos de cambio para {totals.missing_rates} {totals.missing_rates === 1 ? "operación" : "operaciones"}; los totales incompletos no se muestran.</p>}
    <dl className="sales-breakdown">
      <div><dt>Ingreso neto de las ventas</dt><dd>{mxn(totals.net_proceeds)}</dd></div>
      <div><dt>Costo al tipo de cambio de compra</dt><dd>{mxn(totals.cost)}</dd></div>
      <div><dt>Resultado en pesos</dt><dd className={signClass(totals.result)}>{mxn(totals.result)}</dd></div>
      {totals.estimated_sales > 0 && <>
        <div><dt>· de ventas documentadas ({totals.documented_sales})</dt><dd className={signClass(totals.result_documented)}>{mxn(totals.result_documented)}</dd></div>
        <div><dt>· de ventas con datos estimados ({totals.estimated_sales})</dt><dd className={signClass(totals.result_estimated)}>{mxn(totals.result_estimated)}</dd></div>
      </>}
      <div><dt>Dividendos</dt><dd>{mxn(totals.dividends)}</dd></div>
      <div><dt>Retenciones</dt><dd>{mxn(totals.withholding)}</dd></div>
    </dl>
    {totals.estimated_sales > 0 && <p className="muted small">Las estimadas usan costo, precio o fecha inferidos de tus reportes: no las des por buenas hasta anexar los PDF.</p>}
  </section>;
}

function SaleDetail({ sale, close }) {
  const closeRef = useRef(null);
  const reduced = useReducedMotion();
  useEffect(() => {
    closeRef.current?.focus();
    const keydown = (event) => { if (event.key === "Escape") close(); };
    window.addEventListener("keydown", keydown);
    return () => window.removeEventListener("keydown", keydown);
  }, [close, sale.id]);
  return <motion.aside className="sales-drawer" role="dialog" aria-modal="false" aria-labelledby="sales-detail-title"
    initial={reduced ? false : { x: 32, opacity: 0 }} animate={{ x: 0, opacity: 1 }}>
    <div className="sales-section-head"><div><h2 id="sales-detail-title">Detalle de la venta</h2><p className="muted">{sale.instrument} · {mxDate(sale.executed_at)}</p></div>
      <button ref={closeRef} type="button" className="ghost" onClick={close}>Cerrar</button></div>
    <p className="muted small">Cuenta: {sale.account} · Moneda: {sale.currency} · Títulos: {quantityText(sale.quantity)}</p>
    <h3>Desglose contable</h3>
    <dl className="sales-breakdown">
      <div><dt>Ingreso bruto</dt><dd>{fmtMoney(sale.gross_proceeds, sale.currency)}</dd></div>
      <div><dt>Comisión de venta</dt><dd>{fmtMoney(sale.fees, sale.currency)}</dd></div>
      <div><dt>Costo contable FIFO</dt><dd>{fmtMoney(sale.cost_basis_book, sale.currency)}</dd></div>
      <div><dt>Resultado contable</dt><dd className={signClass(sale.realized_pnl_book)}><Value>{fmtGain(sale.realized_pnl_book, sale.currency)}</Value> {sale.currency}</dd></div>
    </dl>
    <p className="muted small">Ingreso bruto − comisión − costo contable = resultado. No es ganancia fiscal ni cálculo de impuestos.</p>
    {sale.result_mxn != null && <><h3>En pesos, de referencia</h3>
      <dl className="sales-breakdown">
        <div><dt>FIX de la venta</dt><dd>{Number(sale.fx_sale).toFixed(4)}</dd></div>
        <div><dt>Ingreso neto</dt><dd>{mxn(sale.net_proceeds_mxn)}</dd></div>
        <div><dt>Costo al FIX de cada compra</dt><dd>{mxn(sale.cost_mxn)}</dd></div>
        <div><dt>Resultado en pesos</dt><dd className={signClass(sale.result_mxn)}>{mxn(sale.result_mxn)}</dd></div>
      </dl></>}
    <h3>Por revisar</h3><ul className="sales-pending">{sale.pending.map((p) => <li key={p}>{p}</li>)}</ul>
  </motion.aside>;
}

/* Solo sale en papel: todas las ventas del ejercicio, sin el filtro de búsqueda y con sus pendientes. */
function PrintSheet({ year, account, sales }) {
  return <section className="print-only" aria-hidden="true">
    <h2>Ventas del ejercicio {year} · {account ?? "Todas las cuentas"}</h2>
    {sales.length > 0 && <table><thead><tr><th>Fecha</th><th>Emisora</th><th className="num">Títulos</th><th className="num">Ingreso bruto</th><th className="num">Comisión</th><th className="num">Costo FIFO</th><th className="num">Resultado</th><th className="num">Resultado MXN</th><th>Pendientes</th></tr></thead>
      <tbody>{sales.map((s) => <tr key={s.id}><td>{mxDate(s.executed_at)}</td><td>{s.ticker || s.instrument}</td><td className="num">{quantityText(s.quantity)}</td><td className="num">{fmtMoney(s.gross_proceeds, s.currency)}</td><td className="num">{fmtMoney(s.fees, s.currency)}</td><td className="num">{fmtMoney(s.cost_basis_book, s.currency)}</td><td className="num">{fmtGain(s.realized_pnl_book, s.currency)} {s.currency}</td><td className="num">{fmtAmount(s.result_mxn, "MXN")}</td><td>{s.pending.join("; ")}</td></tr>)}</tbody></table>}
  </section>;
}

export default function Ventas() {
  const router = useRouter();
  const [year, setYear] = useState(THIS_YEAR);
  const [account, setAccount] = useState("");
  const [accounts, setAccounts] = useState([]);
  const [accountsError, setAccountsError] = useState("");
  const [state, setState] = useState({ status: "loading" });
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState(null);
  const [importing, setImporting] = useState(false);
  const [revision, setRevision] = useState(0);
  const [exportError, setExportError] = useState("");
  const [preparing, setPreparing] = useState(false);
  const triggerRef = useRef(null);
  const [fetching, setFetching] = useState(false);
  const [fxMessage, setFxMessage] = useState("");

  useEffect(() => {
    let alive = true;
    api("/api/v1/accounts").then((data) => { if (alive) setAccounts(Array.isArray(data) ? data : data.results ?? []); })
      .catch((error) => { if (alive) setAccountsError(error.message); });
    return () => { alive = false; };
  }, []);
  useEffect(() => {
    let alive = true;
    const suffix = account ? `?account=${encodeURIComponent(account)}` : "";
    Promise.all([api(`/api/v1/tax/years/${year}/summary${suffix}`), api(`/api/v1/tax/years/${year}/sales${suffix}`)])
      .then(([summary, sales]) => { if (alive) setState({ status: "ready", summary, sales }); })
      .catch((error) => {
        if (!alive) return;
        if (error instanceof ApiError && (error.status === 401 || error.status === 403)) router.replace("/login");
        else setState({ status: "error", message: error.message });
      });
    return () => { alive = false; };
  }, [year, account, revision, router]);

  async function fetchRates() {
    setFetching(true); setFxMessage("");
    try {
      const suffix = account ? `?account=${encodeURIComponent(account)}` : "";
      const result = await api(`/api/v1/tax/years/${year}/fx${suffix}`, { method: "POST" });
      if (result.reason) setFxMessage(result.reason);
      setRevision((x) => x + 1);
    } catch (error) { setFxMessage(error.message); }
    setFetching(false);
  }
  function resetFilter(setter, value, current) {
    if (value === current) return; // sin cambio no se vuelve a pedir nada: se quedaría en «Cargando…»
    setSelected(null); setFxMessage(""); setState({ status: "loading" }); setter(value);
  }
  const closeDetail = useCallback(() => { setSelected(null); triggerRef.current?.focus(); }, []);
  async function download(ext) {
    setExportError("");
    try {
      const suffix = account ? `?account=${encodeURIComponent(account)}` : "";
      const blob = await apiDownloadGet(`/api/v1/tax/years/${year}/export${ext === "xlsx" ? ".xlsx" : ""}${suffix}`);
      const url = URL.createObjectURL(blob); const link = document.createElement("a");
      link.href = url; link.download = `ventas-${year}.${ext}`; link.click(); URL.revokeObjectURL(url);
    } catch (error) { setExportError(error.message); }
  }
  async function downloadForAccountant() {
    setExportError(""); setPreparing(true);
    try {
      const url = URL.createObjectURL(await apiDownloadGet("/api/v1/tax/accountant.xlsx")); const link = document.createElement("a");
      link.href = url; link.download = "resumen-contador.xlsx"; link.click(); URL.revokeObjectURL(url);
    } catch (error) { setExportError(error.message); }
    setPreparing(false);
  }
  const sales = state.status === "ready" ? state.sales.filter((s) => `${s.ticker} ${s.instrument}`.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase())) : [];

  return <main className="wrap sales-page">
    <header className="top"><div><h1>Ventas por ejercicio</h1><p className="muted">Resumen contable preliminar; no es declaración ni cálculo de impuestos.</p></div>
      <div className="actions"><button type="button" className="ghost" onClick={() => setImporting((value) => !value)} aria-expanded={importing} aria-controls="sales-import-region"><Icon name="upload" /> Importar movimientos</button>
        <button type="button" className="ghost" onClick={() => download("csv")} disabled={state.status !== "ready"}><Icon name="download" /> CSV de este ejercicio</button>
        <button type="button" className="ghost" onClick={() => window.print()} disabled={state.status !== "ready"}><Icon name="print" /> Imprimir o guardar PDF</button>
        <button type="button" onClick={() => download("xlsx")} disabled={state.status !== "ready"}><Icon name="download" /> Excel de este ejercicio</button></div></header>
    <section className="card sales-accountant" aria-labelledby="accountant-title"><div className="sales-section-head"><div><h2 id="accountant-title">Resumen para tu contador</h2>
      <p className="muted small">Un Excel con todos los ejercicios y todas las cuentas: ventas, compras de cada venta, dividendos y dudas por resolver. Incluye todas tus ventas; no lleva tu nombre ni el de tus cuentas.</p></div>
      <button type="button" className="ghost" onClick={downloadForAccountant} disabled={preparing}><Icon name="download" /> {preparing ? "Preparando…" : "Excel de todos los años"}</button></div></section>
    <YearEnd revision={revision} />
    <TaxYears revision={revision} />
    <TaxClasses revision={revision} onChange={() => setRevision((x) => x + 1)} />
    <DividendTax revision={revision} />
    <SalesReview revision={revision} />
    <div className="sales-filters"><label>Cuenta <select value={account} onChange={(e) => resetFilter(setAccount, e.target.value, account)}><option value="">Todas las cuentas</option>{accounts.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}</select></label>
      <label>Ejercicio (hora de México) <select value={year} onChange={(e) => resetFilter(setYear, Number(e.target.value), year)}>{YEARS.map((y) => <option key={y}>{y}</option>)}</select></label></div>
    {accountsError && <p role="alert" className="notice warn">No se pudieron cargar las cuentas: {accountsError}</p>}
    {exportError && <p role="alert" className="notice warn">No se pudo exportar: {exportError}</p>}
    <div id="sales-import-region">{importing && <SalesImport accounts={accounts} initialAccount={account} onClose={() => setImporting(false)} onConfirmed={() => { setSelected(null); setRevision((x) => x + 1); }} />}</div>
    {state.status === "loading" && <Loading rows={[64, 240, 120, 280]} />}
    {state.status === "error" && <p role="alert" className="error">{state.message}</p>}
    {state.status === "ready" && <><p className="notice warn" role="note">{state.summary.warning}</p>
      {state.summary.mxn.dividend_events + state.summary.sales_count > 0 && <PesoSummary totals={state.summary.mxn} busy={fetching} message={fxMessage} fetchRates={fetchRates} />}
      {state.summary.sales_count > 0 && <CostoPromedio key={revision} year={year} account={account} />}
      {state.summary.sales_count === 0 ? <section className="card sales-empty"><h2>Sin ventas en {year}</h2>
        <p>Cuando registres o importes ventas de este ejercicio aparecerán aquí con su costo y pendientes.</p>
        <div className="actions"><button type="button" onClick={() => setImporting(true)}>Importar movimientos</button><Link className="btn ghost" href="/">Ver portafolio</Link></div></section>
        : <><section className="sales-summary" aria-label="Resumen del ejercicio">
          {Object.entries(state.summary.by_currency).map(([cur, t]) => <div className="sales-summary-currency" key={cur}>
            <div><span>Ventas · {cur}</span><strong>{fmtMoney(t.gross_proceeds, cur)}</strong></div>
            <div><span>Costo contable · {cur}</span><strong>{fmtMoney(t.cost_basis_book, cur)}</strong></div>
            <div><span>Resultado contable · {cur}</span><strong className={signClass(t.realized_pnl_book)}><Value>{fmtGain(t.realized_pnl_book, cur)}</Value> {cur}</strong></div>
          </div>)}<div className="sales-count"><span>Operaciones</span><strong>{state.summary.sales_count}</strong><small>{state.summary.unreconciled_manual_sales} sin conciliar · {state.summary.tax_pending_count} con revisión fiscal</small></div>
        </section>
        <section className="sales-table-section"><div className="sales-section-head"><div><h2>Mesa de ventas</h2><p className="muted small">Selecciona una operación para ver su desglose.</p></div>
          <label>Buscar emisora <input type="search" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Nombre o símbolo" /></label></div>
          <div className="tablewrap"><table><caption className="sr">Ventas del ejercicio {year}</caption><thead><tr><th>Fecha</th><th>Emisora</th><th className="num">Títulos</th><th className="num">Ingreso bruto</th><th className="num">Comisión</th><th className="num">Costo FIFO</th><th className="num">Resultado contable</th><th>Pendientes</th><th>Detalle</th></tr></thead>
          <tbody>{sales.map((s) => <tr key={s.id}><td>{mxDate(s.executed_at)}</td><th scope="row"><button type="button" className="sales-row-trigger" onClick={(event) => { triggerRef.current = event.currentTarget; setSelected(s); }} aria-label={`Abrir detalle de ${s.ticker || s.instrument} del ${mxDate(s.executed_at)}`}>{s.ticker && s.ticker !== s.instrument ? `${s.ticker} · ${s.instrument}` : s.instrument}</button></th><td className="num">{quantityText(s.quantity)}</td><td className="num">{fmtMoney(s.gross_proceeds, s.currency)}</td><td className="num">{fmtMoney(s.fees, s.currency)}</td><td className="num">{fmtMoney(s.cost_basis_book, s.currency)}</td><td className={`num ${signClass(s.realized_pnl_book)}`}><Value>{fmtGain(s.realized_pnl_book, s.currency)}</Value> {s.currency}</td><td>{s.pending.length} por revisar</td><td><button type="button" className="ghost" onClick={(event) => { triggerRef.current = event.currentTarget; setSelected(s); }} aria-label={`Ver detalle de ${s.ticker || s.instrument} del ${mxDate(s.executed_at)}`}>Ver detalle</button></td></tr>)}</tbody></table></div>
          {!sales.length && <p className="muted">No hay ventas que coincidan con la búsqueda.</p>}
        </section></>}
    </>}
    {state.status === "ready" && <PrintSheet year={year} account={accounts.find((a) => String(a.id) === account)?.name} sales={state.sales} />}
    {selected && <SaleDetail sale={selected} close={closeDetail} />}
  </main>;
}
