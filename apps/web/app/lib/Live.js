"use client";

import { useState } from "react";

/**
 * Cifra que se tiñe un momento si sube o baja mientras se ve. `scope` identifica de dónde sale (reporte, moneda…):
 * al cambiar de origen la cifra es otra, no un movimiento del precio, y no se marca.
 */
export default function Live({ value, scope, children }) {
  const [seen, setSeen] = useState({ value, scope, dir: undefined, n: 0 });
  if (seen.value !== value || seen.scope !== scope) {
    const comparable = seen.scope === scope && seen.value != null && value != null;
    const diff = comparable ? Number(value) - Number(seen.value) : 0;
    setSeen({ value, scope, dir: diff > 0 ? "up" : diff < 0 ? "down" : undefined, n: seen.n + 1 });
  }
  return <span key={seen.n} className="live" data-dir={seen.dir}>{children}</span>;
}
