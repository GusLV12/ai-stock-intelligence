"use client";

import { useEffect, useRef } from "react";

/** Botón con un panel que se abre encima, sin mover lo de abajo; se cierra con Escape o al pulsar fuera. */
export default function DropPanel({ label, className = "", children }) {
  const box = useRef(null);
  useEffect(() => {
    const outside = (event) => { if (box.current?.open && !box.current.contains(event.target)) box.current.open = false; };
    document.addEventListener("pointerdown", outside);
    return () => document.removeEventListener("pointerdown", outside);
  }, []);
  function onKeyDown(event) {
    if (event.key !== "Escape" || !box.current.open) return;
    box.current.open = false;
    box.current.querySelector("summary").focus();
  }
  return <details ref={box} className={`drop-panel ${className}`.trim()} onKeyDown={onKeyDown}>
    <summary>{label}</summary>
    {children}
  </details>;
}
