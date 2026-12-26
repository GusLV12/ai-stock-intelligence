"use client";

import { useEffect, useState } from "react";
import { api, fmtDateTime } from "../lib/api";
import { backupSummary } from "../lib/backup";

/** Copia en otra unidad, por si falla el disco de esta PC. Solo se escribe al pulsar el botón. */
function Outside({ data, busy, onCopy, onRefresh }) {
  return <div className="backup-outside">
    <h3>Copia fuera de esta PC</h3>
    <p>{data.last ? `La última se hizo el ${fmtDateTime(data.last)}, desde esta pantalla.` : "Todavía no has hecho ninguna desde aquí."} Si falla el disco de esta PC, es la que te queda.</p>
    {data.drives.length > 0 ? <ul>{data.drives.map((d) => <li key={d.drive}>
      <span>Unidad {d.drive}: <small className="src">{Math.floor(d.free_bytes / 1e9).toLocaleString("es-MX")} GB libres · {d.last ? `última copia: ${fmtDateTime(d.last)}` : "sin copias de la app"}</small></span>
      <button type="button" className="ghost" disabled={busy} onClick={() => onCopy(d.drive)}>Copiar a {d.drive}:</button>
    </li>)}</ul> : <p className="muted">No hay otra unidad conectada.</p>}
    <button type="button" className="ghost" disabled={busy} onClick={onRefresh}>Buscar unidades</button>
    <p className="muted small">Se guarda en la carpeta «backups» de esa unidad, sin cifrar: quien abra el archivo puede ver tus movimientos. Comprueba que sea una memoria o un disco externo, no otra partición del mismo disco.</p>
  </div>;
}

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

  async function load() {
    setBusy(true); setMessage(""); setError("");
    try { setStatus(await api("/api/v1/settings/backup")); } catch (e) { setError(e.message); }
    setBusy(false);
  }

  async function create(drive) {
    setBusy(true); setMessage(""); setError("");
    try {
      const made = await api("/api/v1/settings/backup", { method: "POST", body: drive ? { drive } : {} });
      setStatus(made);
      setMessage(drive ? `Copia creada y verificada en ${drive}:\\backups: ${made.name}. Expulsa la unidad antes de quitarla.` : `Respaldo creado y verificado: ${made.name}`);
    } catch (e) { setError(e.message); }
    setBusy(false);
  }

  return <section className="card" aria-labelledby="backup-title">
    <h2 id="backup-title">Respaldos</h2>
    {status && <p className={status.stale ? "notice warn" : undefined}>{backupSummary(status)}</p>}
    <p className="muted small">La copia queda en este equipo. Al abrir la app con iniciar.ps1 se hace una sola si la última tiene más de siete días.</p>
    <button type="button" className="ghost" onClick={() => create()} disabled={busy || !status?.available}>{busy ? "Respaldando…" : "Respaldar ahora"}</button>
    {status?.available && <Outside data={status.outside} busy={busy} onCopy={create} onRefresh={load} />}
    {message && <p role="status" style={{ overflowWrap: "anywhere" }}>{message}</p>}
    {error && <p className="error" role="alert">{error}</p>}
  </section>;
}
