"use client";

import { useEffect, useState } from "react";
import { api } from "../lib/api";

/** Lo que se escribe en miles de millones o en millones de dólares. */
export const UNITS = { min_market_cap: 1e9, min_dollar_volume: 1e6 };

export const PERCENTS = ["min_margin_of_safety", "max_debt_to_assets", "min_revenue_growth", "min_roic", "max_dilution", "min_operating_margin", "min_eps_growth", "min_fcf_growth"];
const PLAIN = ["min_fscore", "max_pe", "sector", "country"];
const text = (v) => (v == null ? "" : String(v));
const FLAGS = ["require_positive_fcf", "require_fresh_data", "allow_partial_fscore"];

/** 0.07 → "7" (sin los decimales sobrantes de multiplicar en binario). */
const toPercent = (v) => (v == null ? "" : String(Number((Number(v) * 100).toFixed(6))));

function fill(form, params) {
  for (const key of PLAIN) form.elements[key].value = text(params[key]);
  for (const [key, unit] of Object.entries(UNITS)) form.elements[key].value = params[key] == null ? "" : String(Number(params[key]) / unit);
  for (const key of PERCENTS) form.elements[key].value = toPercent(params[key]);
  for (const key of FLAGS) form.elements[key].checked = Boolean(params[key]);
  form.elements.as_of.value = "";
}

/** Combinaciones de filtros con nombre. Va dentro del formulario del screener. */
export default function SavedFilters({ formRef, readParams, onAuthError }) {
  const [items, setItems] = useState([]);
  const [name, setName] = useState("");
  const [note, setNote] = useState(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let alive = true;
    api("/api/v1/screeners/saved")
      .then((list) => alive && setItems(list))
      .catch((err) => alive && !onAuthError(err) && setNote({ error: true, text: err.message }));
    return () => { alive = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- solo al abrir la pantalla
  }, []);

  async function change(action, text) {
    setBusy(true);
    try {
      await action();
      setItems(await api("/api/v1/screeners/saved"));
      setNote({ text });
    } catch (err) {
      if (!onAuthError(err)) setNote({ error: true, text: err.message });
    }
    setBusy(false);
  }

  function save() {
    const label = name.trim();
    const exists = items.some((i) => i.name.toLowerCase() === label.toLowerCase());
    change(async () => {
      await api("/api/v1/screeners/saved", { method: "POST", body: { name: label, params: readParams(new FormData(formRef.current)) } });
      setName("");
    }, exists ? `«${label}» se actualizó.` : `«${label}» se guardó.`);
  }

  return (
    <fieldset className="screener-saved">
      <legend>Filtros guardados</legend>
      {items.length > 0 && (
        <ul>
          {items.map((item) => (
            <li key={item.id}>
              <button type="button" className="ghost" onClick={() => { fill(formRef.current, item.params); setNote({ text: `«${item.name}» está en el formulario. Pulsa «Ejecutar y guardar».` }); }}>{item.name}</button>
              <button type="button" className="ghost" disabled={busy} aria-label={`Borrar ${item.name}`} onClick={() => change(() => api(`/api/v1/screeners/saved/${item.id}`, { method: "DELETE" }), `«${item.name}» se borró.`)}>Borrar</button>
            </li>
          ))}
        </ul>
      )}
      <label className="field"><span>Nombre para guardar estos filtros</span>
        <input value={name} maxLength={60} autoComplete="off" placeholder="Calidad con margen" onChange={(e) => setName(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); if (name.trim() && !busy) save(); } }} />
        <small className="muted">Si repites un nombre, se reemplaza. La fecha no se guarda.</small>
      </label>
      <button type="button" className="ghost" disabled={busy || !name.trim()} onClick={save}>Guardar filtros</button>
      {note && <p role={note.error ? "alert" : "status"} className={note.error ? "error" : "muted small"}>{note.text}</p>}
    </fieldset>
  );
}
