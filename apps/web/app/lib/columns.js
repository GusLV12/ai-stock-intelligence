"use client";

import { useMemo, useSyncExternalStore } from "react";
import DropPanel from "./DropPanel";

const EVENT = "asi-columns-change";

function subscribe(notify) {
  window.addEventListener(EVENT, notify);
  window.addEventListener("storage", notify); // otra pestaña
  return () => { window.removeEventListener(EVENT, notify); window.removeEventListener("storage", notify); };
}

function read(key) {
  try { return localStorage.getItem(key); } catch { return null; }
}

/** Columnas elegidas de una tabla, guardadas en este navegador. `columns`: { key, fixed?, extra? }; las `extra` empiezan ocultas. */
export function useColumns(name, columns) {
  const key = `asi-columns-${name}`;
  const saved = useSyncExternalStore(subscribe, () => read(key), () => null);
  const shown = useMemo(() => {
    let chosen = null;
    try { chosen = JSON.parse(saved); } catch { /* algo ajeno: valen las de siempre */ }
    return columns.filter((c) => c.fixed || (Array.isArray(chosen) ? chosen.includes(c.key) : !c.extra));
  }, [saved, columns]);
  function save(keys) {
    try {
      if (keys) localStorage.setItem(key, JSON.stringify(keys)); else localStorage.removeItem(key);
    } catch { /* sin almacenamiento no se puede recordar */ }
    window.dispatchEvent(new Event(EVENT));
  }
  const toggle = (column) => {
    const keys = shown.map((c) => c.key);
    save(keys.includes(column) ? keys.filter((k) => k !== column) : [...keys, column]);
  };
  return { shown, toggle, reset: () => save(null), custom: saved != null };
}

/** Menú de casillas para elegir columnas. */
export function ColumnPicker({ columns, picker }) {
  const visible = new Set(picker.shown.map((c) => c.key));
  return <DropPanel className="column-picker" label="Columnas">
    <fieldset>
      <legend className="sr">Columnas de la tabla</legend>
      {columns.filter((c) => !c.fixed).map((c) => <label key={c.key}><input type="checkbox" checked={visible.has(c.key)} onChange={() => picker.toggle(c.key)} /> {c.label}</label>)}
      {picker.custom && <button type="button" className="ghost" onClick={picker.reset}>Volver a las de siempre</button>}
      <p className="muted small">Se guarda en este navegador. En pantallas angostas la tabla muestra solo lo principal.</p>
    </fieldset>
  </DropPanel>;
}
