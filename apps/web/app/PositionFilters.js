"use client";

import { useState } from "react";
import { fmtAmount, fmtGain, signClass } from "./lib/api";
import DropPanel from "./lib/DropPanel";
import Icon from "./lib/Icon";

const isUp = (value) => value != null && Number(value) > 0;
const isDown = (value) => value != null && Number(value) < 0;

const STATES = [
  { key: "all", label: "Todas", test: () => true },
  { key: "gain", label: "Con ganancia", test: (p) => isUp(p.unrealized_pnl) },
  { key: "loss", label: "Con pérdida", test: (p) => isDown(p.unrealized_pnl) },
  { key: "up", label: "Suben hoy", test: (p) => isUp(p.day_change_pct) },
  { key: "down", label: "Bajan hoy", test: (p) => isDown(p.day_change_pct) },
];
const NO_SECTOR = "Sin clasificar";
const EMPTY = { text: "", state: "all", sector: "", rules: [] };

const sectorOf = (p) => p.sector ?? NO_SECTOR;
const describe = (rule, columns) => `${columns.find((c) => c.key === rule.key).label} ${rule.op === "min" ? "≥" : "≤"} ${rule.value.replace("-", "−")}${rule.key.endsWith("_pct") ? " %" : ""}`;

/** Filtros de la tabla de posiciones. No se guardan: al volver a entrar se ve la cartera completa.
    Lo que no tiene dato no cumple una condición sobre ese dato. */
export function usePositionFilters(rows) {
  const [filters, setFilters] = useState(EMPTY);
  const { text, state, sector, rules } = filters;
  const wanted = text.trim().toUpperCase();
  const inState = STATES.find((s) => s.key === state).test;
  const visible = rows.filter((p) => p.ticker.toUpperCase().includes(wanted) && inState(p) && (!sector || sectorOf(p) === sector)
    && rules.every((r) => p[r.key] != null && (r.op === "min" ? Number(p[r.key]) >= Number(r.value) : Number(p[r.key]) <= Number(r.value))));
  return {
    filters, visible,
    active: Boolean(wanted || state !== "all" || sector || rules.length),
    set: (change) => setFilters((old) => ({ ...old, ...change })),
    clear: () => setFilters(EMPTY),
  };
}

/** Condición sobre una cifra: columna, mínimo o máximo, y valor. */
function RuleForm({ columns, onAdd }) {
  const [value, setValue] = useState("");
  function add(event) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    onAdd({ key: form.get("key"), op: form.get("op"), value });
    setValue("");
  }
  return <form className="filter-rule" onSubmit={add}>
    <label>Cifra
      <select name="key" defaultValue="unrealized_pct">{columns.map((c) => <option key={c.key} value={c.key}>{c.label}</option>)}</select>
    </label>
    <label>Condición
      <select name="op"><option value="min">Mínimo</option><option value="max">Máximo</option></select>
    </label>
    <label>Valor
      <input type="number" step="any" required value={value} onChange={(e) => setValue(e.target.value)} />
    </label>
    <button type="submit" className="ghost">Añadir condición</button>
  </form>;
}

/** Barra de filtros; `children` son los demás controles de la tabla. */
export default function PositionFilters({ rows, columns, control, children }) {
  const { filters: { text, state, sector, rules }, set } = control;
  const sectors = [...new Set(rows.map(sectorOf))].sort((a, b) => a.localeCompare(b, "es-MX"));
  // Una condición nueva sobre la misma cifra y el mismo límite sustituye a la anterior.
  const addRule = (rule) => set({ rules: [...rules.filter((r) => r.key !== rule.key || r.op !== rule.op), rule] });
  return <div className="position-filters" role="search" aria-label="Filtrar posiciones">
    <div className="filter-search">
      <Icon name="search" size={16} />
      <input type="search" aria-label="Buscar emisora" placeholder="Buscar emisora" value={text} onChange={(e) => set({ text: e.target.value })} autoComplete="off" spellCheck={false} maxLength={20} />
    </div>
    <div className="segmented" role="group" aria-label="Mostrar">
      {STATES.map((s) => <button key={s.key} type="button" aria-pressed={state === s.key} onClick={() => set({ state: s.key })}>{s.label}</button>)}
    </div>
    {/* En el teléfono las mismas opciones van en una lista: cinco botones ocuparían dos filas. */}
    <select className="filter-state" aria-label="Mostrar" value={state} onChange={(e) => set({ state: e.target.value })}>
      {STATES.map((s) => <option key={s.key} value={s.key}>{s.label}</option>)}
    </select>
    {(sectors.length > 1 || sector) && <select aria-label="Sector" value={sector} onChange={(e) => set({ sector: e.target.value })}>
      <option value="">Todos los sectores</option>
      {sectors.map((name) => <option key={name}>{name}</option>)}
    </select>}
    <DropPanel label={<><Icon name="screener" size={15} /> Más filtros</>}>
      <RuleForm columns={columns} onAdd={addRule} />
    </DropPanel>
    {children}
    {rules.length > 0 && <ul className="filter-rules" aria-label="Condiciones">
      {rules.map((rule) => <li key={`${rule.key}-${rule.op}`}>
        <button type="button" className="ghost" aria-label={`Quitar ${describe(rule, columns)}`} onClick={() => set({ rules: rules.filter((r) => r !== rule) })}>{describe(rule, columns)} <Icon name="close" size={14} /></button>
      </li>)}
    </ul>}
  </div>;
}

/** Suma de una cifra; si a una posición le falta, no se da un total a medias. */
const sum = (rows, key) => (rows.some((p) => p[key] == null) ? null : rows.reduce((total, p) => total + Number(p[key]), 0));

/** Cuántas quedan a la vista y cuánto suman. */
export function FilterSummary({ control, total, currency }) {
  const { visible, active, clear } = control;
  const gain = sum(visible, "unrealized_pnl");
  return <div className="filter-summary">
    <p role="status">{active && <>
      <b>{visible.length} de {total}</b>
      {visible.length > 0 && <> · valor {fmtAmount(sum(visible, "market_value"), currency)} · ganancia <span className={signClass(gain)}>{fmtGain(gain, currency)}</span></>}
    </>}</p>
    {active && <button type="button" className="quiet" onClick={clear}>Quitar filtros</button>}
  </div>;
}
