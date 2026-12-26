"use client";

import { useEffect, useRef, useState } from "react";
import { api, plural } from "./api";

const URL = "/api/v1/fundamentals/multiples/refresh";
const MAX_WAITS = 5; // el límite de consultas es por minuto: más esperas seguidas significan otro problema

/** Pone al día los estados financieros anuales de las emisoras registradas. Al abrir la pantalla solo pide los que llevan
 * un mes sin consultarse; el botón los pide todos. `onUpdated` avisa cuando llegó algo. */
export default function Statements({ onUpdated }) {
  const [progress, setProgress] = useState("");
  const [message, setMessage] = useState("");
  const alive = useRef(true), busy = useRef(false), updated = useRef(onUpdated);
  useEffect(() => { updated.current = onUpdated; });

  async function run(body) {
    if (busy.current) return;
    busy.current = true;
    let done = 0, waits = 0;
    try {
      while (alive.current) {
        const r = await api(URL, { method: "POST", body });
        if (!alive.current) return;
        done += r.done;
        if (r.stopped && r.retry_after && waits < MAX_WAITS) {
          waits += 1;
          setProgress(`Yahoo pide una pausa; faltan ${r.remaining}…`);
          await new Promise((resolve) => setTimeout(resolve, (r.retry_after + 1) * 1000));
          continue;
        }
        if (r.stopped) { setMessage(`No se terminó de actualizar: ${r.stopped}`); break; }
        if (r.remaining === 0 || r.done === 0) {
          if (done) setMessage(`Listo: ${plural(done, "emisora consultada", "emisoras consultadas")}.`);
          break;
        }
        setProgress(`Trayendo estados financieros… faltan ${r.remaining}`);
      }
    } catch (e) {
      if (alive.current) setMessage(`No se pudieron actualizar: ${e.message}`);
    } finally {
      busy.current = false;
      if (alive.current) { setProgress(""); if (done) updated.current?.(); }
    }
  }

  useEffect(() => {
    alive.current = true;
    const start = setTimeout(() => run({ auto: true }));
    return () => { clearTimeout(start); alive.current = false; };
  }, []);

  return <div className="statements-refresh">
    <button type="button" className="ghost" disabled={progress !== ""} onClick={() => { setMessage(""); setProgress("Trayendo estados financieros…"); run({ since: new Date().toISOString() }); }}>{progress ? "Actualizando…" : "Actualizar estados financieros"}</button>
    <p className="muted small" role="status">{progress || message}</p>
  </div>;
}
