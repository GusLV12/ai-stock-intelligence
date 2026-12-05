"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { api, ApiError, fmtMoney, signClass } from "../lib/api";
import MovimientoForm from "./MovimientoForm";

const PAGE = 100;
const TYPES = { BUY: "Compra", SELL: "Venta", DIVIDEND: "Dividendo", WITHHOLDING: "Retención", DEPOSIT: "Depósito", WITHDRAWAL: "Retiro", SPLIT: "Split" };
const ORIGINS = { MANUAL: "Manual", IMPORT: "PDF / CSV", OPENING: "Saldo de apertura", SNAPSHOT: "Reporte XLSX" };
const mxDate = (date) => new Date(date).toLocaleDateString("es-MX", { timeZone: "America/Mexico_City", year: "numeric", month: "short", day: "numeric" });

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
  const [actionError, setActionError] = useState("");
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
        setState((old) => ({ status: "ready", count: data.count, results: offset === 0 || old.status !== "ready" ? data.results : [...old.results, ...data.results] }));
      })
      .catch((error) => { if (alive) fail(error); });
    return () => { alive = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [account, type, query, offset, revision]);

  function reset(setter, value) { setOffset(0); setState({ status: "loading" }); setter(value); }
  const reload = () => { setOffset(0); setRevision((value) => value + 1); };

  async function reverse(row) {
    if (!window.confirm(`¿Revertir ${TYPES[row.type] ?? row.type} ${row.ticker ?? ""} del ${mxDate(row.date)}? No se borra: queda marcado como revertido.`)) return;
    setActionError("");
    try {
      await api(`/api/v1/portfolio/movements/${row.id}/reverse`, { method: "POST" });
      reload();
    } catch (error) { setActionError(`No se pudo revertir: ${error.message}`); }
  }

  return <main className="wrap sales-page">
    <header className="top"><div><h1>Movimientos</h1>
      <p className="muted">Compras, ventas, dividendos, retenciones y depósitos del libro. Los marcados «Estimado» vienen de tu reporte XLSX y se reemplazan al anexar el PDF con el dato real.</p></div>
      <div className="actions"><button type="button" onClick={() => setCapture((value) => !value)} aria-expanded={capture}>{capture ? "Cerrar captura" : "Capturar movimiento"}</button></div></header>
    {capture && <MovimientoForm accounts={accounts} onSaved={reload} />}
    {actionError && <p role="alert" className="notice warn">{actionError}</p>}
    <form className="sales-filters" onSubmit={(e) => { e.preventDefault(); reset(setQuery, ticker.trim().toUpperCase()); }}>
      <label>Cuenta <select value={account} onChange={(e) => reset(setAccount, e.target.value)}><option value="">Todas las cuentas</option>{accounts.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}</select></label>
      <label>Tipo <select value={type} onChange={(e) => reset(setType, e.target.value)}><option value="">Todos</option>{Object.entries(TYPES).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label>
      <label>Emisora <input type="search" value={ticker} onChange={(e) => setTicker(e.target.value)} placeholder="Ej. NVDA" /></label>
      <button type="submit">Filtrar</button>
    </form>
    {state.status === "loading" && <p role="status">Cargando…</p>}
    {state.status === "error" && <p role="alert" className="error">No se pudieron cargar los movimientos: {state.message}</p>}
    {state.status === "ready" && (state.count === 0
      ? <section className="card sales-empty"><h2>Sin movimientos</h2><p>Carga tu reporte XLSX y tus PDF de DriveWealth en «Importar y exportar GBM» para ver aquí tu historial.</p></section>
      : <section className="sales-table-section">
        <p className="muted small" role="status">{state.count} movimiento(s); mostrando {state.results.length}.</p>
        <div className="tablewrap"><table><caption className="sr">Historial de movimientos</caption>
          <thead><tr><th>Fecha</th><th>Tipo</th><th>Emisora</th><th className="num">Títulos</th><th className="num">Precio</th><th className="num">Comisión</th><th className="num">Efectivo</th><th>Origen</th><th>Acción</th></tr></thead>
          <tbody>{state.results.map((m) => <tr key={m.id} style={m.status === "REVERSED" ? { opacity: 0.55, textDecoration: "line-through" } : undefined}>
            <td>{mxDate(m.date)}</td>
            <td>{TYPES[m.type] ?? m.type}{m.estimated && <small className="src">Estimado</small>}{m.status === "REVERSED" && <small className="src">Revertido</small>}</td>
            <th scope="row">{m.ticker ?? m.instrument_name ?? "—"}</th>
            <td className="num">{m.quantity ?? "—"}</td><td className="num">{m.price != null ? fmtMoney(m.price, m.currency) : "—"}</td><td className="num">{m.fees != null ? fmtMoney(m.fees, m.currency) : "—"}</td>
            <td className={`num ${signClass(m.amount)}`}>{m.amount != null ? fmtMoney(m.amount, m.currency) : "—"}</td>
            <td>{ORIGINS[m.origin] ?? m.origin}</td>
            <td>{m.status !== "REVERSED" && <button type="button" className="ghost" onClick={() => reverse(m)} aria-label={`Revertir ${TYPES[m.type] ?? m.type} ${m.ticker ?? ""} del ${mxDate(m.date)}`}>Revertir</button>}</td>
          </tr>)}</tbody></table></div>
        {state.results.length < state.count && <div className="actions"><button type="button" className="ghost" onClick={() => setOffset((value) => value + PAGE)}>Mostrar más</button></div>}
      </section>)}
  </main>;
}
