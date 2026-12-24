"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { api, ApiError, fmtDateTime, fmtQuote, fmtQty } from "./lib/api";

const describe = (t) => `${fmtDateTime(t.executed_at)}: ${fmtQty(t.quantity)} a ${fmtQuote(t.price, "USD")} USD`;

/** Indicar a mano qué operación del libro explica un cambio entre reportes. No crea ni modifica operaciones. */
export default function DifferenceLink({ item, account, title, onChanged }) {
  const router = useRouter();
  const [chosen, setChosen] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function run(path, options) {
    setBusy(true); setError("");
    try {
      await api(path, options);
      await onChanged();
    } catch (e) {
      if (e instanceof ApiError && (e.status === 401 || e.status === 403)) router.replace("/login");
      else setError(e.message);
    } finally { setBusy(false); }
  }

  const links = item.links ?? [];
  const candidates = item.candidates ?? [];
  if (!links.length && !candidates.length) return null;
  return (
    <div className="difference-link" role="group" aria-label={title}>
      <strong className="small">{title}</strong>
      {links.map((t) => <p key={t.transaction} className="small">Explicado por ti con {describe(t)}. <button type="button" className="ghost" disabled={busy} aria-label={`Quitar el enlace de ${item.ticker}`} onClick={() => run(`/api/v1/imports/difference-links/${t.transaction}`, { method: "DELETE" })}>Quitar enlace</button></p>)}
      {candidates.length > 0 && <form onSubmit={(e) => { e.preventDefault(); run("/api/v1/imports/difference-links", { method: "POST", body: { account, difference: item.id, transaction: chosen } }); }}>
        <label className="small">Operación que lo explica
          <select value={chosen} disabled={busy} onChange={(e) => setChosen(e.target.value)} required>
            <option value="">Elige una de tu libro</option>
            {candidates.map((t) => <option key={t.transaction} value={t.transaction}>{describe(t)}</option>)}
          </select>
        </label>
        <button type="submit" className="ghost" disabled={busy || !chosen}>{busy ? "Guardando…" : "Enlazar"}</button>
      </form>}
      {error && <p role="alert" className="error small">{error}</p>}
    </div>
  );
}
