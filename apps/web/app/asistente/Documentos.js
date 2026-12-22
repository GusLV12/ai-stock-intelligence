"use client";

import { useEffect, useRef, useState } from "react";
import { api, apiUpload } from "../lib/api";

const URL = "/api/v1/assistant/documents";

/** Documentos que el asistente puede consultar. Solo se guarda su texto, en la base de la app. */
export default function Documentos() {
  const [docs, setDocs] = useState(null);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [asking, setAsking] = useState(null);
  const inputRef = useRef(null);
  useEffect(() => { api(URL).then(setDocs).catch((e) => setMessage(e.message)); }, []);

  async function run(action) {
    setBusy(true); setMessage("");
    try { setMessage(await action()); setDocs(await api(URL)); } catch (e) { setMessage(e.message); }
    setBusy(false); setAsking(null);
  }
  function upload(event) {
    const file = event.target.files[0];
    if (!file) return;
    run(async () => {
      try {
        const doc = await apiUpload(URL, file);
        return doc.pages_without_text > 0 ? `«${doc.name}» cargado. Páginas sin texto legible: ${doc.pages_without_text} de ${doc.pages}.` : `«${doc.name}» cargado.`;
      } finally { if (inputRef.current) inputRef.current.value = ""; }
    });
  }
  return (
    <details className="card">
      <summary>Documentos para consultar{docs ? ` (${docs.length})` : ""}</summary>
      <p className="muted small">PDF con texto o TXT, hasta 10 MB. Se guarda solo el texto. No subas documentos con datos que no quieras en esta base.</p>
      <label className="field"><span>Agregar documento</span><input ref={inputRef} type="file" accept=".pdf,.txt" onChange={upload} disabled={busy} /></label>
      {message && <p role="status">{message}</p>}
      {docs?.length > 0 && <ul>{docs.map((d) => (
        <li key={d.id}>{d.name} <span className="muted small">({d.pages === 1 ? "1 página" : `${d.pages} páginas`})</span>{" "}
          {asking === d.id
            ? <><button type="button" disabled={busy} onClick={() => run(async () => { await api(`${URL}/${d.id}`, { method: "DELETE" }); return `«${d.name}» borrado.`; })}>Confirmar</button>{" "}
              <button type="button" className="ghost" onClick={() => setAsking(null)}>Cancelar</button></>
            : <button type="button" className="ghost" disabled={busy} onClick={() => setAsking(d.id)} aria-label={`Borrar ${d.name}`}>Borrar</button>}
        </li>))}</ul>}
    </details>
  );
}
