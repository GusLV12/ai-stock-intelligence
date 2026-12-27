"use client";

import { useState } from "react";
import Icon from "./Icon";

/** Lo que no tiene dato va siempre al final, sin importar el sentido del orden. */
export function sortRows(rows, { key, dir }, columns) {
  const column = columns.find((c) => c.key === key);
  const value = column?.value ?? ((row) => row[key]);
  const sign = dir === "asc" ? 1 : -1;
  return [...rows].sort((a, b) => {
    const [x, y] = [value(a), value(b)];
    if (x == null || y == null) return (x == null) - (y == null);
    return sign * (column?.text ? String(x).localeCompare(String(y), "es-MX") : Number(x) - Number(y));
  });
}

export function useSort(key, dir = "desc") {
  const [sort, setSort] = useState({ key, dir });
  const toggle = (column) => setSort((old) => (old.key === column.key
    ? { key: column.key, dir: old.dir === "asc" ? "desc" : "asc" }
    : { key: column.key, dir: column.text ? "asc" : "desc" }));
  return [sort, toggle];
}

/** Encabezados que ordenan al pulsarlos. Cada columna: { key, label, text?, wide?, value? }. */
export function SortHead({ columns, sort, onSort }) {
  return <thead><tr>{columns.map((c) => {
    const active = sort.key === c.key;
    return <th key={c.key} scope="col" className={`${c.text ? "" : "num"}${c.wide ? " col-wide" : ""}`} aria-sort={active ? (sort.dir === "asc" ? "ascending" : "descending") : undefined}>
      <button type="button" className="sort" onClick={() => onSort(c)}>{c.label}<Icon name="sort" size={14} /></button>
    </th>;
  })}</tr></thead>;
}
