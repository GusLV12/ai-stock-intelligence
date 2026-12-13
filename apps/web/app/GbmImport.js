"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { api, apiDownloadGet, apiUpload, ApiError, fmtDateTime, fmtQty } from "./lib/api";
import { MotionPanel } from "./lib/Motion";

const LABELS = { ok: "Coincide", diferencia: "Diferencia", falta_en_libro: "Falta en el libro", falta_en_reporte: "Falta en el reporte" };
const CASH_LABELS = { ok: "Coincide", diferencia: "Diferencia", no_comparable: "No comparable", sin_dato: "Sin dato" };
const PENDING_LABELS = { pendiente_revision: "Pendiente de revisión", registrada: "Registrada", estimada: "Estimada, falta el PDF", parcial: "Parcial", falta_registrar: "Falta registrar la venta" };
const STATUS_LABELS = { VALID: "Se anexará", COVERED: "Cubierta (no se anexa)", DUPLICATE: "Ya anexada", CONFIRMED: "Anexada", INVALID: "Inválida", DISCREPANCY: "Requiere revisión" };
const OP_LABELS = { BUY: "Compra", SELL: "Venta", DIV: "Dividendo", DIVNRA: "Retención", CDEP: "Depósito" };
const MAX_ROWS = 300;

export default function GbmImport({ onImported }) {
  const router = useRouter();
  const [accounts, setAccounts] = useState([]);
  const [account, setAccount] = useState("");
  const [file, setFile] = useState(null);
  const [date, setDate] = useState("");
  const [result, setResult] = useState(null);
  const [plan, setPlan] = useState(null);
  const [planError, setPlanError] = useState("");
  const [applied, setApplied] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [warning, setWarning] = useState("");
  const [pending, setPending] = useState([]);
  const [pendingLoading, setPendingLoading] = useState(false);
  const [pendingError, setPendingError] = useState("");
  const [pdfFiles, setPdfFiles] = useState([]);
  const [pdf, setPdf] = useState(null);
  const [pdfFilter, setPdfFilter] = useState("VALID");
  const [pdfResult, setPdfResult] = useState(null);
  const [fixRates, setFixRates] = useState({});

  // Una sesión vencida lleva al inicio de sesión, igual que en el resto de las pantallas.
  function fail(e) {
    if (e instanceof ApiError && (e.status === 401 || e.status === 403)) router.replace("/login");
    else setError(e.message);
  }

  // Si el reporte ya se guardó, un fallo al refrescar el resumen no debe parecer un fallo de la carga.
  async function refreshSummary() {
    try { await onImported?.(); setWarning(""); }
    catch (e) { setWarning(`Los cambios se guardaron, pero no se pudo actualizar el resumen: ${e.message}`); }
  }

  async function loadPending(id) {
    if (!id) { setPending([]); return; }
    setPendingLoading(true);
    try {
      const data = await api(`/api/v1/imports/pending-sales?account=${encodeURIComponent(id)}`);
      setPending(data.pending);
      setPendingError("");
    } catch (e) {
      if (e instanceof ApiError && (e.status === 401 || e.status === 403)) router.replace("/login");
      else setPendingError(e.message);
    } finally { setPendingLoading(false); }
  }

  useEffect(() => {
    let active = true;
    if (!account) return;
    api(`/api/v1/imports/pending-sales?account=${encodeURIComponent(account)}`)
      .then((data) => { if (active) { setPending(data.pending); setPendingError(""); } })
      .catch((e) => {
        if (!active) return;
        if (e instanceof ApiError && (e.status === 401 || e.status === 403)) router.replace("/login");
        else setPendingError(e.message);
      })
      .finally(() => { if (active) setPendingLoading(false); });
    return () => { active = false; };
  }, [account, router]);

  useEffect(() => {
    let active = true;
    api("/api/v1/accounts").then((data) => {
      if (!active) return;
      const list = (Array.isArray(data) ? data : data.results ?? []).filter((a) => a.broker === "GBM_USA");
      setAccounts(list);
      if (list.length === 1) setAccount(String(list[0].id));
    }).catch((e) => { if (active) fail(e); });
    return () => { active = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  function changeAccount(value) {
    setAccount(value); setResult(null); setPlan(null); setPlanError(""); setApplied(null);
    setPdf(null); setPdfResult(null); setPending([]); setPendingLoading(Boolean(value)); setError(""); setWarning("");
  }

  async function loadPlan(snapshotId) {
    setPlan(null); setPlanError("");
    try { setPlan(await api(`/api/v1/snapshots/${snapshotId}/sync-plan`)); }
    catch (e) {
      if (e instanceof ApiError && (e.status === 401 || e.status === 403)) router.replace("/login");
      else setPlanError(e.message);
    }
  }

  async function upload(event) {
    event.preventDefault();
    if (!file || !account) return;
    setError(""); setWarning(""); setResult(null); setPlan(null); setApplied(null); setBusy(true);
    try {
      const fields = { account };
      if (date) fields.as_of = new Date(date).toISOString();
      const data = await apiUpload("/api/v1/imports/positions", file, fields);
      setResult(data);
      if (!data.synced_at) await loadPlan(data.id);
      await refreshSummary();
      await loadPending(account);
    } catch (e) { fail(e); }
    finally { setBusy(false); }
  }

  async function applySync() {
    if (!result) return;
    setError(""); setBusy(true);
    try {
      const data = await api(`/api/v1/snapshots/${result.id}/sync`, { method: "POST" });
      setResult(data); setPlan(null); setApplied(data.result);
      await refreshSummary();
      await loadPending(account);
    } catch (e) { fail(e); }
    finally { setBusy(false); }
  }

  async function download(format) {
    setError("");
    try {
      const blob = await apiDownloadGet(`/api/v1/exports?account=${encodeURIComponent(account)}&format=${format}`);
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url; link.download = `movimientos.${format}`; link.click();
      URL.revokeObjectURL(url);
    } catch (e) { fail(e); }
  }

  async function reviewPdf(event) {
    event.preventDefault();
    if (!account || !pdfFiles.length) return;
    setBusy(true); setError(""); setPdf(null); setPdfResult(null);
    try {
      setPdf(await apiUpload("/api/v1/imports/drivewealth", pdfFiles, { account }));
      setPdfFilter("VALID");
    } catch (e) { fail(e); }
    finally { setBusy(false); }
  }

  async function confirmPdf() {
    if (!pdf) return;
    setBusy(true); setError("");
    try {
      const data = await api(`/api/v1/imports/${pdf.id}/confirm`, { method: "POST" });
      setPdfResult(data.result); setPdf(null); setPdfFiles([]);
      await refreshSummary();
      await loadPending(account);
    } catch (e) { fail(e); }
    finally { setBusy(false); }
  }

  async function lookupFix(day) {
    setFixRates((old) => ({ ...old, [day]: { loading: true } }));
    try {
      const data = await api("/api/v1/market/fx/historical-fix", { method: "POST", body: { date: day } });
      setFixRates((old) => ({ ...old, [day]: data }));
    } catch (e) {
      setFixRates((old) => ({ ...old, [day]: { reason: e.message } }));
    }
  }

  const pdfRows = pdf ? pdf.rows.filter((row) => pdfFilter === "ALL" || row.status === pdfFilter) : [];
  const toAttach = pdf?.summary?.VALID ?? 0;

  return (
    <MotionPanel className="portfolio-import" aria-label="Importar y conciliar GBM">
      <div className="portfolio-section-head">
        <div><h2>Actualizar con GBM</h2><p className="muted">Carga el detalle de portafolio USA en XLSX; la app calcula qué compraste y vendiste y lo aplica al libro cuando lo confirmes.</p></div>
        <span className="portfolio-tag">1. Cargar · 2. Revisar · 3. Aplicar</span>
      </div>
      <p className="notice">Al cargar se guarda el reporte y se registran sus precios. El libro solo cambia cuando aplicas los cambios detectados, que se marcan como estimados hasta anexar tus PDF.</p>
      <form className="portfolio-import-form" onSubmit={upload}>
        <label>Cuenta GBM
          <select value={account} disabled={busy} onChange={(e) => changeAccount(e.target.value)} required>
            <option value="">Selecciona una cuenta</option>
            {accounts.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
          </select>
        </label>
        <label>Archivo XLSX <input type="file" accept=".xlsx" onChange={(e) => setFile(e.target.files?.[0] ?? null)} required /></label>
        <label>Fecha del reporte <span className="muted">(solo si el nombre no la incluye)</span>
          <input type="datetime-local" value={date} onChange={(e) => setDate(e.target.value)} />
        </label>
        <button type="submit" disabled={busy || !account || !file}>{busy ? "Procesando…" : "Cargar y comparar"}</button>
      </form>
      {!accounts.length && !error && <p className="muted small">Necesitas una cuenta de GBM Trading USA para importar.</p>}
      {error && <p role="alert" className="notice warn">{error}</p>}
      {warning && <p role="status" className="notice warn">{warning}</p>}
      {account && <section className="portfolio-reconciliation" aria-label="Cambios pendientes entre reportes" aria-busy={pendingLoading}>
        <h3>Posibles ventas pendientes</h3>
        <p className="muted small">Disminuciones entre reportes consecutivos. Pueden incluir transferencias u otros ajustes. El estado indica si el libro ya tiene ventas que expliquen cada baja; las estimadas se reemplazan al anexar el PDF.</p>
        {pendingError && <p role="alert">No se pudieron consultar los pendientes: {pendingError}</p>}
        {pendingLoading && <p role="status">Consultando…</p>}
        {!pendingLoading && !pendingError && !pending.length && <p>No se detectaron disminuciones entre reportes comparables. Reportes con la misma fecha no se comparan.</p>}
        {!pendingLoading && pending.length > 0 && <div className="tablewrap"><table><thead><tr><th>Emisora</th><th>Tipo</th><th>Disminución</th><th>Reporte anterior</th><th>Reporte posterior</th><th>Estado</th></tr></thead>
          <tbody>{pending.map((item) => <tr key={item.id}><th scope="row">{item.ticker}</th><td>{item.kind === "total" ? "Ausente en el reporte" : "Disminución parcial"}</td><td>{fmtQty(item.quantity)}</td><td>{fmtDateTime(item.previous_as_of)}</td><td>{fmtDateTime(item.current_as_of)}</td><td>{PENDING_LABELS[item.status] ?? item.status}{item.status === "parcial" && <small className="src">Faltan {fmtQty(item.remaining)} títulos</small>}</td></tr>)}</tbody>
        </table></div>}
      </section>}
      {result && <MotionPanel className="portfolio-reconciliation" role="status">
        <h3>Resultado de la conciliación</h3>
        <p className="muted small">Reporte del {fmtDateTime(result.as_of)}. {result.synced_at ? "Ya está aplicado al libro." : "Todavía no se aplica al libro."}</p>
        {applied && <p className="notice">Libro actualizado: {applied.created.length} movimiento(s) estimado(s) registrado(s). Revísalos en <Link href="/movimientos">Movimientos</Link>.</p>}
        <div className="tablewrap"><table><caption className="sr">Comparación del reporte con el libro</caption>
          <thead><tr><th>Emisora</th><th>Reportado</th><th>En el libro</th><th>Diferencia</th><th>Estado</th></tr></thead>
          <tbody>{result.reconciliation.map((row, i) => <tr key={`${row.ticker}-${i}`}>
            <th scope="row">{row.ticker}</th><td>{fmtQty(row.reported_quantity)}</td><td>{fmtQty(row.ledger_quantity)}</td>
            <td>{fmtQty(row.quantity_diff)}</td><td>{LABELS[row.status] ?? row.status}</td>
          </tr>)}</tbody>
        </table></div>
        {result.synced_at && result.reconciliation.some((row) => row.status === "diferencia") && <p className="muted small">Una «Diferencia» con cantidades iguales es de costo: GBM promedia el costo y el libro usa FIFO.</p>}
        {result.cash_reconciliation && <p className="muted small">Efectivo: {CASH_LABELS[result.cash_reconciliation.status] ?? result.cash_reconciliation.status}. Reportado {result.cash_reconciliation.reported ?? "—"} USD; {result.cash_reconciliation.reason ?? `libro ${result.cash_reconciliation.ledger} USD`}</p>}
      </MotionPanel>}
      {result && !result.synced_at && <section className="portfolio-reconciliation" aria-label="Cambios detectados" aria-busy={busy}>
        <h3>Cambios detectados para el libro</h3>
        {planError && <p role="alert" className="notice warn">{planError}</p>}
        {plan && !plan.moves.length && <p>El libro ya coincide con el reporte; no hay compras ni ventas que registrar.</p>}
        {plan && plan.moves.length > 0 && <>
          <p className="muted small">{plan.note}</p>
          <div className="tablewrap"><table><caption className="sr">Compras y ventas estimadas</caption>
            <thead><tr><th>Acción</th><th>Emisora</th><th>Títulos</th><th>Precio estimado</th><th>Base del precio</th><th>Libro → reporte</th></tr></thead>
            <tbody>{plan.moves.map((m) => <tr key={`${m.ticker}-${m.action}`}>
              <td>{m.action === "BUY" ? "Compra" : "Venta"} <small className="src">{m.blocked ? "No se aplicará" : "Estimado"}</small></td><th scope="row">{m.ticker}{m.new_instrument && <small className="src">Emisora nueva</small>}</th>
              <td>{fmtQty(m.quantity)}</td><td>{m.price ?? "—"}</td><td>{m.blocked ?? m.price_basis}</td><td>{fmtQty(m.ledger_quantity)} → {fmtQty(m.reported_quantity)}</td>
            </tr>)}</tbody>
          </table></div>
          <button type="button" disabled={busy || !plan.moves.some((m) => !m.blocked)} onClick={applySync}>{busy ? "Aplicando…" : `Aplicar ${plan.moves.filter((m) => !m.blocked).length} movimiento(s) al libro`}</button>
        </>}
      </section>}
      <section className="portfolio-reconciliation" aria-label="Anexar PDF de DriveWealth">
        <h3>Anexar compras, ventas y dividendos de tus PDF</h3>
        <p className="muted small">Carga tus estados de cuenta y confirmaciones de DriveWealth. Primero se revisan; nada llega al libro hasta que lo anexes. Lo anterior al saldo de apertura ya está incluido en tus cantidades y no se vuelve a sumar; los dividendos y depósitos sí se anexan.</p>
        <form className="portfolio-import-form" onSubmit={reviewPdf}>
          <label>Archivos PDF<input type="file" accept="application/pdf,.pdf" multiple onChange={(e) => { setPdfFiles(Array.from(e.target.files ?? [])); setPdf(null); setPdfResult(null); }} required /></label>
          <button type="submit" disabled={busy || !account || !pdfFiles.length}>{busy ? "Revisando…" : "Revisar PDF"}</button>
        </form>
        {!account && pdfFiles.length > 0 && <p className="muted small">Selecciona una cuenta GBM arriba para revisar los PDF.</p>}
        {pdfResult?.discrepancies > 0 && <p role="status" className="notice warn">{pdfResult.discrepancies} operación(es) quedaron sin anexar porque requieren revisión. Vuelve a cargar los PDF cuando tengas los que faltan.</p>}
        {pdfResult && <p role="status" className="notice">Anexado: {pdfResult.created} operación(es), {pdfResult.cash_events} dividendo(s), retención(es) o depósito(s){pdfResult.replaced ? `, ${pdfResult.replaced} movimiento(s) estimado(s) reemplazado(s)` : ""}; {pdfResult.covered} cubierta(s) por la apertura y {pdfResult.skipped_duplicates} duplicada(s) omitida(s). Revísalo en <Link href="/movimientos">Movimientos</Link>.</p>}
        {pdf && <div role="status">
          <h4>Documentos</h4>
          <ul className="small">{pdf.documents.map((doc, i) => <li key={`${doc.sha256}-${i}`}>{doc.name}: {doc.error ? `no se pudo leer (${doc.error})` : doc.duplicate_of ? "idéntico a otro de la selección" : `${doc.type === "confirmation" ? "confirmación" : "estado de cuenta"}, ${doc.rows} fila(s), ${doc.warnings} sin interpretar`}</li>)}</ul>
          <p>{Object.entries(pdf.summary).map(([key, count]) => `${STATUS_LABELS[key] ?? key}: ${count}`).join(" · ")}</p>
          <label>Mostrar
            <select value={pdfFilter} onChange={(e) => setPdfFilter(e.target.value)}>
              <option value="VALID">Se anexarán</option><option value="COVERED">Cubiertas</option><option value="DISCREPANCY">Requieren revisión</option><option value="DUPLICATE">Ya anexadas</option><option value="ALL">Todas</option>
            </select>
          </label>
          {pdfRows.length === 0 ? <p className="muted">No hay filas con este filtro.</p> : <div className="tablewrap"><table><caption className="sr">Eventos leídos de los PDF</caption>
            <thead><tr><th>Fecha</th><th>Tipo</th><th>Emisora</th><th>Títulos</th><th>Precio</th><th>Comisión</th><th>Importe</th><th>FIX</th><th>Estado</th></tr></thead>
            <tbody>{pdfRows.slice(0, MAX_ROWS).map((row) => {
              const d = row.data;
              const trade = d.kind === "TRADE";
              return <tr key={row.row}>
                <td>{d.trade_date}{d.time_inferred && <small className="src">Hora inferida</small>}</td><td>{OP_LABELS[d.operation] ?? d.operation}</td><th scope="row">{d.ticker ?? "—"}</th>
                <td>{trade ? fmtQty(d.quantity) : "—"}</td><td>{trade ? d.price : "—"}</td><td>{trade ? d.fees : "—"}</td><td>{d.amount ?? "—"}</td>
                <td>{fixRates[d.trade_date]?.available ? `${fixRates[d.trade_date].rate} MXN/USD` : fixRates[d.trade_date]?.reason ?? <button type="button" className="ghost" disabled={fixRates[d.trade_date]?.loading} onClick={() => lookupFix(d.trade_date)}>{fixRates[d.trade_date]?.loading ? "Consultando…" : "Consultar"}</button>}</td>
                <td>{STATUS_LABELS[row.status] ?? row.status}{row.errors?.[0] && <small className="src">{row.errors[0]}</small>}</td>
              </tr>;
            })}</tbody>
          </table></div>}
          {pdfRows.length > MAX_ROWS && <p className="muted small">Mostrando las primeras {MAX_ROWS} de {pdfRows.length} filas.</p>}
          <p className="muted small">La comisión de los estados se deriva del importe (el estado ya la incluye); la de las confirmaciones viene desglosada. El FIX es diario y no es el tipo de cambio fiscal.</p>
          <button type="button" disabled={busy || !toAttach} onClick={confirmPdf}>{busy ? "Anexando…" : toAttach ? `Anexar ${toAttach} evento(s) al libro` : "No hay nada nuevo que anexar"}</button>
        </div>}
      </section>
      <div className="portfolio-export"><div><h3>Exportar movimientos</h3><p className="muted small">CSV para volver a importar o JSON para consulta. No sustituyen un respaldo completo.</p></div>
        <div className="actions"><button type="button" className="ghost" disabled={!account} onClick={() => download("csv")}>Descargar CSV</button>
          <button type="button" className="ghost" disabled={!account} onClick={() => download("json")}>Descargar JSON</button></div>
      </div>
    </MotionPanel>
  );
}
