"use client";

import { useEffect, useState } from "react";
import { api } from "../lib/api";
import { backupSummary } from "../lib/backup";

/** Copia local de la base, sin cifrar. El respaldo cifrado sigue siendo respaldar.ps1. */
export default function Backup() {
  const [status, setStatus] = useState(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    let alive = true;
    api("/api/v1/settings/backup").then((data) => { if (alive) setStatus(data); }).catch((e) => { if (alive) setError(e.message); });
    return () => { alive = false; };
  }, []);

  async function create() {
    setBusy(true); setMessage(""); setError("");
    try {
      const made = await api("/api/v1/settings/backup", { method: "POST" });
      setStatus(made);
      setMessage(`Respaldo creado y verificado: ${made.name}`);
    } catch (e) { setError(e.message); }
    setBusy(false);
  }

  return <section className="card" aria-labelledby="backup-title">
    <h2 id="backup-title">Respaldos</h2>
    {status && <p className={status.stale ? "notice warn" : undefined}>{backupSummary(status)}</p>}
    <p className="muted small">La copia queda en este equipo y sin cifrar: guarda otra fuera, por ejemplo en una memoria USB. Al abrir la app con iniciar.ps1 se hace una sola si la última tiene más de siete días.</p>
    <button type="button" className="ghost" onClick={create} disabled={busy || !status?.available}>{busy ? "Respaldando…" : "Respaldar ahora"}</button>
    {message && <p role="status" style={{ overflowWrap: "anywhere" }}>{message}</p>}
    {error && <p className="error" role="alert">{error}</p>}
  </section>;
}
