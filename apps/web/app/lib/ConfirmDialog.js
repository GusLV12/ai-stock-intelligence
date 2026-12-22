"use client";

import { useEffect, useId, useRef, useState } from "react";

/**
 * Confirmación dentro de la página para acciones que cambian datos.
 * `onConfirm` hace el trabajo: si falla, el motivo se muestra aquí mismo y se puede reintentar.
 */
export default function ConfirmDialog({ title, confirmLabel, onConfirm, onClose, children }) {
  const ref = useRef(null);
  const id = useId();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  // Con showModal el navegador encierra el foco, cierra con Escape y devuelve el foco al botón de origen.
  useEffect(() => {
    if (!ref.current.open) ref.current.showModal();
  }, []);

  async function confirm() {
    setBusy(true);
    setError("");
    try {
      await onConfirm();
      ref.current?.close();
    } catch (err) {
      setError(err.message);
      setBusy(false);
    }
  }

  return (
    <dialog ref={ref} className="confirm-dialog" aria-labelledby={id} onClose={onClose} onCancel={(e) => { if (busy) e.preventDefault(); }}>
      <h2 id={id}>{title}</h2>
      {children}
      {error && <p role="alert" className="error small">{error}</p>}
      <div className="actions">
        <button type="button" className="ghost" autoFocus disabled={busy} onClick={() => ref.current.close()}>Cancelar</button>
        <button type="button" disabled={busy} onClick={confirm}>{busy ? "Guardando…" : confirmLabel}</button>
      </div>
    </dialog>
  );
}
