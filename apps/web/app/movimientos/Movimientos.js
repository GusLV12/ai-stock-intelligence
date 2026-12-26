"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { api, ApiError, fmtAmount, fmtQty, fmtQuote } from "../lib/api";
import BrokerCosts from "./BrokerCosts";
import MovimientoForm, { TYPES } from "./MovimientoForm";
import ConfirmDialog from "../lib/ConfirmDialog";
import Loading from "../lib/Loading";

const PAGE = 100;
const ORIGINS = { MANUAL: "Manual", IMPORT: "PDF / CSV", OPENING: "Saldo de apertura", SNAPSHOT: "Reporte XLSX", PDF_COVERED: "PDF · no sumado al libro" };
const mxDate = (date) => new Date(date).toLocaleDateString("es-MX", { timeZone: "America/Mexico_City", year: "numeric", month: "short", day: "numeric" });

// Entradas y salidas de efectivo: solo signo, sin verde ni rojo. Una compra no es una pérdida ni un depósito una ganancia.
function fmtCash(value, currency) {
  if (value == null) return "—";
  const n = Number(value);
  return `${n > 0 ? "+" : ""}${fmtAmount(n, currency)}`;
}

// El FIX de Banxico de ese día; en fin de semana o asueto vale el anterior y se dice de qué fecha es.
function fixText(m) {
  const own = new Date(m.date).toLocaleDateString("en-CA", { timeZone: "America/Mexico_City" });
  const day = m.fx_date !== own && new Date(`${m.fx_date}T12:00:00Z`).toLocaleDateString("es-MX", { timeZone: "UTC", month: "short", day: "numeric" });
  return `FIX ${Number(m.fx_rate).toFixed(4)}${day ? ` del ${day}` : ""}`;
}

export default function Movimientos() {
  const router = useRouter();
  const [accounts, setAccounts] = useState([]);
  const [account, setAccount] = useState("");
  const [type, setType] = useState("");
  const [ticker, setTicker] = useState("");
  const [query, setQuery] = useState("");
  const [offset, setOffset] = useState(0);
  const [capture, setCapture] = useState(false);
  const [revision, setRevision] = useState(0);
  const [reversing, setReversing] = useState(null);
  const [state, setState] = useState({ status: "loading" });

  function fail(error) {
    if (error instanceof ApiError && (error.status === 401 || error.status === 403)) router.replace("/login");
    else setState({ status: "error", message: error.message });
  }

  useEffect(() => {
    let alive = true;
    api("/api/v1/accounts").then((data) => { if (alive) setAccounts(Array.isArray(data) ? data : data.results ?? []); })
      .catch((error) => { if (alive) fail(error); });
    return () => { alive = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    let alive = true;
    const params = new URLSearchParams({ limit: String(PAGE), offset: String(offset) });
    if (account) params.set("account", account);
    if (type) params.set("type", type);
    if (query) params.set("ticker", query);
    api(`/api/v1/portfolio/movements?${params}`)
      .then((data) => {
        if (!alive) return;
        setState((old) => ({ status: "ready", count: data.count, results: offset === 0 || !old.results ? data.results : [...old.results, ...data.results] }));
      })
      .catch((error) => { if (alive) fail(error); });
    return () => { alive = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [account, type, query, offset, revision]);

  // Al filtrar se conservan las filas (atenuadas) hasta que llega la respuesta, para que la tabla no salte.
  const busy = () => setState((old) => (old.results ? { ...old, status: "busy" } : { status: "loading" }));
  function filter(setter, current, value) {
    if (current === value) return;
    setOffset(0); busy(); setter(value);
  }
  function clearFilters() {
    setTicker(""); setOffset(0); busy(); setAccount(""); setType(""); setQuery("");
  }
  const reload = () => { setOffset(0); setRevision((value) => value + 1); };

  async function reverse(row) {
    try {
      await api(`/api/v1/portfolio/movements/${row.id}/reverse`, { method: "POST" });
      reload();
    } catch (error) { throw new Error(`No se pudo revertir: ${error.message}`); }
  }

  const filtered = Boolean(account || type || query);
  const accountName = (id) => accounts.find((a) => a.id === id)?.name;

  return <main className="wrap sales-page">
    <header className="top">
      <div><h1>Movimientos</h1><p className="muted">Libro contable e historial documentado en PDF, del más reciente al más antiguo.</p></div>
      <button type="button" className={capture ? "ghost" : undefined} onClick={() => setCapture((value) => !value)} aria-expanded={capture}>{capture ? "Cerrar captura" : "Capturar movimiento"}</button>
    </header>
    {capture && <MovimientoForm accounts={accounts} onSaved={reload} />}
    {reversing && <ReverseDialog row={reversing} onConfirm={() => reverse(reversing)} onClose={() => setReversing(null)} />}

    <BrokerCosts revision={revision} />

    <form className="filter-bar" aria-label="Filtrar movimientos" onSubmit={(e) => { e.preventDefault(); filter(setQuery, query, ticker.trim().toUpperCase()); }}>
      {accounts.length > 1 && <label>Cuenta <select value={account} onChange={(e) => filter(setAccount, account, e.target.value)}><option value="">Todas las cuentas</option>{accounts.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}</select></label>}
      <label>Tipo <select value={type} onChange={(e) => filter(setType, type, e.target.value)}><option value="">Todos</option>{Object.entries(TYPES).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label>
      <label>Emisora <input type="search" value={ticker} onChange={(e) => { setTicker(e.target.value); if (!e.target.value) filter(setQuery, query, ""); }} placeholder="Ej. NVDA" autoComplete="off" /></label>
      <button type="submit" className="ghost">Buscar</button>
      {filtered && <button type="button" className="quiet" onClick={clearFilters}>Quitar filtros</button>}
    </form>

    {state.status === "loading" && <Loading rows={[360]} />}
    {state.status === "error" && <p role="alert" className="error">No se pudieron cargar los movimientos: {state.message}</p>}
    {state.results && (state.count === 0
      ? (filtered
        ? <section className="card sales-empty"><h2>Ningún movimiento coincide</h2><p>No hay movimientos con estos filtros. Prueba con otro tipo o emisora.</p></section>
        : <section className="card sales-empty"><h2>Sin movimientos</h2><p>Carga tu reporte XLSX y tus PDF de DriveWealth en «Importar y exportar GBM», dentro de <Link href="/">Portafolio</Link>, o captura el primero aquí.</p></section>)
      : <History rows={state.results} count={state.count} busy={state.status === "busy"} accountName={accounts.length > 1 ? accountName : () => null} onReverse={setReversing} onMore={() => setOffset((value) => value + PAGE)} />)}
  </main>;
}

const typeLabel = (m) => (m.origin === "OPENING" ? "Saldo de apertura" : (TYPES[m.type] ?? m.type));
// En un split la cantidad es la razón (títulos nuevos por cada uno), no títulos.
const quantityText = (m) => (m.type === "SPLIT" ? `×${fmtQty(m.quantity)}` : fmtQty(m.quantity));

function ReverseDialog({ row, onConfirm, onClose }) {
  const unit = row.currency ? ` ${row.currency}` : "";
  const facts = [
    ["Movimiento", [typeLabel(row), row.ticker ?? row.instrument_name].filter(Boolean).join(" · ")],
    ["Fecha", mxDate(row.date)],
    row.quantity != null && [row.type === "SPLIT" ? "Razón" : "Títulos", quantityText(row)],
    row.price != null && ["Precio", `${fmtQuote(row.price, row.currency)}${unit}`],
    row.amount != null && ["Efectivo", `${fmtCash(row.amount, row.currency)}${unit}`],
    row.amount_mxn != null && ["En pesos", `${fmtCash(row.amount_mxn, "MXN")} MXN (${fixText(row)})`],
    ["Origen", ORIGINS[row.origin] ?? row.origin],
  ].filter(Boolean);
  return <ConfirmDialog title="¿Revertir este movimiento?" confirmLabel="Revertir" onConfirm={onConfirm} onClose={onClose}>
    <dl>{facts.map(([term, value]) => <div key={term}><dt>{term}</dt><dd>{value}</dd></div>)}</dl>
    <p className="muted small">No se borra: queda marcado como revertido y deja de contar en tu libro.</p>
  </ConfirmDialog>;
}

function History({ rows, count, busy, accountName, onReverse, onMore }) {
  // La moneda se dice una vez; si hubiera más de una, cada importe lleva la suya.
  const currencies = new Set(rows.map((m) => m.currency).filter(Boolean));
  const shared = currencies.size === 1 ? [...currencies][0] : null;
  const unit = (m) => (shared || !m.currency ? "" : ` ${m.currency}`);
  return <section className="data-table movements" aria-busy={busy}>
    <p className="muted small" role="status">
      {count} {count === 1 ? "movimiento" : "movimientos"}{rows.length < count && `, mostrando ${rows.length}`}{shared && ` · importes en ${shared}`}
    </p>
    {rows.some((m) => m.estimated) && <p className="notice">Los marcados como estimados salen de comparar tus reportes XLSX; se reemplazan por el dato real al anexar el PDF.</p>}
    {rows.some((m) => m.fx_rate) && <p className="muted small">En pesos: con el dólar FIX de Banxico de ese día. Es una referencia, no el tipo de cambio que te aplicó el broker.</p>}
    <div className="tablewrap"><table><caption className="sr">Historial de movimientos</caption>
      <thead><tr>
        <th scope="col" className="col-wide">Fecha</th><th scope="col">Tipo</th><th scope="col">Emisora</th>
        <th scope="col" className="num col-wide">Títulos</th><th scope="col" className="num col-wide">Precio</th><th scope="col" className="num col-wide">Comisión</th>
        <th scope="col" className="num">Efectivo</th><th scope="col" className="num col-wide">En pesos</th><th scope="col" className="col-wide">Origen</th><th scope="col"><span className="sr">Acción</span></th>
      </tr></thead>
      <tbody>{rows.map((m) => {
        const label = typeLabel(m);
        const origin = ORIGINS[m.origin] ?? m.origin;
        const owner = accountName(m.account);
        const quantity = quantityText(m);
        const reversed = m.status === "REVERSED";
        return <tr key={m.id} className={reversed ? "is-reversed" : undefined}>
          <td className="col-wide nowrap">{mxDate(m.date)}{m.time_inferred && <small className="src">Hora inferida</small>}</td>
          <td>
            <span className="tag-line">{label}{m.estimated && <span className="badge">Estimado</span>}{reversed && <span className="badge">Revertido</span>}</span>
            <small className="src col-narrow">{mxDate(m.date)}</small>
            <small className="src col-narrow">{origin}{owner && ` · ${owner}`}</small>
          </td>
          <th scope="row">{m.ticker ?? m.instrument_name ?? "—"}</th>
          <td className="num col-wide figure">{quantity}</td>
          <td className="num col-wide figure">{m.price != null ? `${fmtQuote(m.price, m.currency)}${unit(m)}` : "—"}</td>
          <td className="num col-wide figure">{m.fees != null ? `${fmtAmount(m.fees, m.currency)}${unit(m)}` : "—"}</td>
          <td className="num">
            <span className="figure">{m.amount != null ? `${fmtCash(m.amount, m.currency)}${unit(m)}` : "—"}</span>
            {m.quantity != null && <small className="src col-narrow">{quantity}{m.price != null && ` × ${fmtQuote(m.price, m.currency)}`}</small>}
            {Number(m.fees) > 0 && <small className="src col-narrow">comisión {fmtAmount(m.fees, m.currency)}</small>}
            {m.amount_mxn != null && <small className="src col-narrow">{fmtCash(m.amount_mxn, "MXN")} MXN</small>}
            {m.fx_rate && <small className="src col-narrow">{fixText(m)}</small>}
          </td>
          <td className="num col-wide">
            <span className="figure">{fmtCash(m.amount_mxn, "MXN")}</span>
            {m.fx_rate ? <small className="src">{fixText(m)}</small> : m.currency === "USD" && <small className="src">Sin FIX guardado</small>}
          </td>
          <td className="col-wide">{origin}{owner && <small className="src">{owner}</small>}</td>
          <td className="row-action">{!reversed && !m.historical && <button type="button" className="quiet" onClick={() => onReverse(m)} aria-label={`Revertir ${label} ${m.ticker ?? ""} del ${mxDate(m.date)}`}>Revertir</button>}</td>
        </tr>;
      })}</tbody></table></div>
    {rows.length < count && <div className="actions"><button type="button" className="ghost" disabled={busy} onClick={onMore}>Mostrar más</button></div>}
  </section>;
}
