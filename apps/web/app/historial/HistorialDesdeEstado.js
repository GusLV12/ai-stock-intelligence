"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { api, ApiError, apiUpload, fmtAmount, plural } from "../lib/api";

const PATH = "/api/v1/imports/statement-history";

export default function HistorialDesdeEstado() {
  const router = useRouter();
  const [accounts, setAccounts] = useState([]);
  const [account, setAccount] = useState("");
  const [files, setFiles] = useState([]);
  const [preview, setPreview] = useState(null);
  const [done, setDone] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  function fail(e) {
    if (e instanceof ApiError && (e.status === 401 || e.status === 403)) router.replace("/login");
    else setError(e.message);
  }

  useEffect(() => {
    let alive = true;
    api("/api/v1/accounts").then((data) => {
      if (!alive) return;
      const list = (Array.isArray(data) ? data : data.results ?? []).filter((a) => a.broker === "GBM_USA");
      setAccounts(list);
      if (list.length === 1) setAccount(String(list[0].id));
    }).catch((e) => { if (alive) fail(e); });
    return () => { alive = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function send(confirm) {
    setBusy(true); setError("");
    if (!confirm) { setPreview(null); setDone(null); }
    try {
      const data = await apiUpload(PATH, files, confirm ? { account, confirm: "true" } : { account });
      if (confirm) { setDone(data); setPreview(null); } else setPreview(data);
    } catch (e) { fail(e); }
    finally { setBusy(false); }
  }

  const result = done ?? preview;

  return (
    <main className="wrap sales-page">
      <header className="top"><div>
        <h1>Libro desde tus estados de cuenta</h1>
        <p className="muted">Toma las posiciones del primer estado y anexa las compras, ventas, dividendos y depósitos reales de tus PDF. Los saldos de apertura anteriores quedan revertidos, no se borran. Antes de guardar se hace un respaldo.</p>
      </div></header>
      <form className="sales-filters" onSubmit={(e) => { e.preventDefault(); send(false); }}>
        <label>Cuenta GBM <select value={account} disabled={busy} onChange={(e) => { setAccount(e.target.value); setPreview(null); setDone(null); }} required>
          <option value="">Selecciona una cuenta</option>
          {accounts.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
        </select></label>
        <label>Estados y confirmaciones (PDF) <input type="file" accept="application/pdf,.pdf" multiple required disabled={busy}
          onChange={(e) => { setFiles(Array.from(e.target.files ?? [])); setPreview(null); setDone(null); }} /></label>
        <button type="submit" disabled={busy || !account || !files.length}>{busy && !preview ? "Revisando…" : "Revisar sin guardar"}</button>
      </form>
      {error && <p role="alert" className="notice warn">{error}</p>}
      {done && <p role="status" className="notice">Libro actualizado. {done.backup && <>Respaldo previo: {done.backup}. </>}Revísalo en <Link href="/movimientos">Movimientos</Link>.</p>}
      {result && <section className="sales-table-section" aria-label="Resultado">
        <h2>{done ? "Lo que se guardó" : "Lo que se guardaría"}</h2>
        <p role="status">Del {result.from} al {result.to}: {result.openings.length} posiciones iniciales, {result.trades} compras y ventas, {result.cash_events} movimientos de efectivo. Quedan {result.positions} posiciones, iguales a tu último estado. {plural(result.replaced_openings, "saldo de apertura anterior se revierte", "saldos de apertura anteriores se revierten")}.</p>
        {result.unreadable.length > 0 && <p className="muted small">Sin operaciones legibles: {result.unreadable.join(", ")}.</p>}
        <div className="tablewrap"><table><caption className="sr">Posiciones iniciales</caption>
          <thead><tr><th>Emisora</th><th className="num">Títulos al inicio</th><th className="num">Costo total (USD)</th><th>De dónde sale el costo</th></tr></thead>
          <tbody>{result.openings.map((o) => <tr key={o.ticker}><th scope="row">{o.ticker}</th><td className="num">{o.quantity}</td><td className="num">{fmtAmount(o.cost_basis, "USD")}</td><td>{o.basis}</td></tr>)}</tbody>
        </table></div>
        <p className="muted small">Lo anterior al primer estado queda sin fecha de compra, así que el rendimiento anualizado no se calcula. Lo operado después del último estado no está en tus PDF.</p>
        {preview && <div className="actions"><button type="button" disabled={busy} onClick={() => send(true)}>{busy ? "Guardando…" : "Guardar en mi libro"}</button></div>}
      </section>}
    </main>
  );
}
