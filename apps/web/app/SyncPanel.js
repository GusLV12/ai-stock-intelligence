"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { api, ApiError, fmtDateTime, fmtMoney, fmtQty, plural } from "./lib/api";

const noSession = (e) => e instanceof ApiError && (e.status === 401 || e.status === 403);
const ACTIONS = { BUY: "Compra", SELL: "Venta" };

/* Ajusta el libro al último reporte. Siempre se muestra el plan antes de escribir y se confirma. */
export default function SyncPanel({ account, version, onApplied }) {
  const router = useRouter();
  const [plan, setPlan] = useState(null);
  const [error, setError] = useState("");
  const [done, setDone] = useState(null);
  const [accepted, setAccepted] = useState(false);
  const [busy, setBusy] = useState(false);
  const [revision, setRevision] = useState(0);

  useEffect(() => {
    let active = true;
    api(`/api/v1/imports/positions?account=${encodeURIComponent(account)}`)
      .then((data) => { if (active) { setPlan(data); setAccepted(false); } })
      .catch((e) => { if (!active) return; if (noSession(e)) router.replace("/login"); else setError(e.message); });
    return () => { active = false; };
  }, [account, version, revision, router]);

  const moves = plan?.moves ?? [];
  const applicable = moves.filter((m) => !m.blocked).length;

  async function apply() {
    setBusy(true); setError(""); setDone(null);
    try {
      setDone(await api(`/api/v1/snapshots/${plan.snapshot}/sync`, { method: "POST", body: { token: plan.token } }));
      await onApplied?.();
    } catch (e) { if (noSession(e)) { router.replace("/login"); return; } setError(e.message); }
    setRevision((x) => x + 1);
    setBusy(false);
  }

  if (!error && !plan?.snapshot) return null;
  return <section className="portfolio-reconciliation" aria-label="Ajustar el libro al reporte">
    <h3>Ajustar el libro al reporte</h3>
    {plan?.snapshot && <p className="muted small">Último reporte: {fmtDateTime(plan.as_of)}</p>}
    {error && <p role="alert" className="notice warn">{error}</p>}
    {done && <p role="status" className="notice">{Number(done.created) === 1 ? "Se registró" : "Se registraron"} {plural(done.created, "movimiento estimado", "movimientos estimados")}. {done.backup ? `Copia previa de la base: ${done.backup}.` : "No se hizo copia automática de la base."} Revísalos en <Link href="/movimientos">Movimientos</Link>.</p>}
    {plan?.matches && <p>Las cantidades del libro coinciden con el reporte.</p>}
    {plan?.reason && <p className="notice warn">No se puede aplicar: {plan.reason}</p>}
    {moves.length > 0 && <>
      <p className="notice warn">Son movimientos estimados: llevan la fecha del reporte y un precio inferido, y cuentan en tus ventas del ejercicio hasta que anexes los PDF. Si ya tienes los PDF, anéxalos primero.</p>
      <div className="tablewrap"><table><caption className="sr">Movimientos que se crearían</caption>
        <thead><tr><th>Emisora</th><th>Movimiento</th><th>Títulos</th><th>Precio estimado</th><th>De dónde sale el precio</th></tr></thead>
        <tbody>{moves.map((m) => <tr key={`${m.ticker}-${m.action}`}><th scope="row">{m.ticker}</th><td>{ACTIONS[m.action] ?? m.action}</td><td>{fmtQty(m.quantity)}</td><td>{m.price == null ? "—" : fmtMoney(m.price, "USD")}</td><td>{m.blocked ? `No se aplica. ${m.blocked}` : m.price_basis.replace("GBM_REPORT", "reporte de GBM")}</td></tr>)}</tbody>
      </table></div>
      {applicable > 0 && <>
        <label className="check"><input type="checkbox" checked={accepted} onChange={(e) => setAccepted(e.target.checked)} /> Entiendo que la fecha y el precio son estimados</label>
        <button type="button" disabled={busy || !accepted} onClick={apply}>{busy ? "Aplicando…" : `Aplicar ${plural(applicable, "movimiento", "movimientos")} al libro`}</button>
      </>}
    </>}
  </section>;
}
