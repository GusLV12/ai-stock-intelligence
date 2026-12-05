"use client";

import { useState } from "react";
import { api } from "../lib/api";

const LABELS = { BUY: "Compra", SELL: "Venta", DIVIDEND: "Dividendo", WITHHOLDING: "Retención", DEPOSIT: "Depósito", WITHDRAWAL: "Retiro", SPLIT: "Split" };
const EMPTY = { ticker: "", quantity: "", price: "", fees: "", amount: "", ratio: "" };

export default function MovimientoForm({ accounts, onSaved }) {
  const [account, setAccount] = useState("");
  const [type, setType] = useState("BUY");
  const [date, setDate] = useState("");
  const [values, setValues] = useState(EMPTY);
  const [allow, setAllow] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [done, setDone] = useState("");

  const selected = account || (accounts.length === 1 ? String(accounts[0].id) : "");
  const trade = type === "BUY" || type === "SELL";
  const cash = !trade && type !== "SPLIT";
  const withTicker = type !== "DEPOSIT" && type !== "WITHDRAWAL";
  const set = (name) => (event) => setValues((old) => ({ ...old, [name]: event.target.value }));

  async function submit(event) {
    event.preventDefault();
    setBusy(true); setError(""); setDone("");
    const body = { account: Number(selected), type, date, allow_identical: allow };
    if (withTicker) body.ticker = values.ticker.trim().toUpperCase();
    if (trade) Object.assign(body, { quantity: values.quantity, price: values.price, ...(values.fees && { fees: values.fees }) });
    if (cash) body.amount = values.amount;
    if (type === "SPLIT") body.ratio = values.ratio;
    try {
      await api("/api/v1/portfolio/movements/new", { method: "POST", body });
      setValues(EMPTY); setAllow(false);
      setDone(`${LABELS[type]} registrada en el libro.`);
      onSaved();
    } catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }

  const number = (name, label, required = true) => (
    <label>{label}<input type="number" step="any" min="0" value={values[name]} onChange={set(name)} required={required} /></label>
  );

  return (
    <form className="sales-filters" aria-label="Capturar movimiento" onSubmit={submit}>
      <label>Cuenta del movimiento <select value={selected} onChange={(e) => setAccount(e.target.value)} required>
        <option value="">Selecciona una cuenta</option>
        {accounts.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
      </select></label>
      <label>Movimiento <select value={type} onChange={(e) => { setType(e.target.value); setError(""); setDone(""); }}>
        {Object.entries(LABELS).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
      </select></label>
      <label>Fecha<input type="date" value={date} onChange={(e) => setDate(e.target.value)} required /></label>
      {withTicker && <label>Símbolo<input value={values.ticker} onChange={set("ticker")} maxLength={20} required /></label>}
      {trade && <>{number("quantity", "Títulos")}{number("price", "Precio (USD)")}{number("fees", "Comisión (USD)", false)}</>}
      {cash && number("amount", "Importe (USD)")}
      {type === "SPLIT" && number("ratio", "Títulos nuevos por cada uno")}
      {type !== "SPLIT" && <label><span>Registrar aunque sea idéntico</span><input type="checkbox" checked={allow} onChange={(e) => setAllow(e.target.checked)} /></label>}
      <button type="submit" disabled={busy}>{busy ? "Guardando…" : "Guardar movimiento"}</button>
      {type === "SPLIT" && <p className="muted small">Ejemplos: 2 para un split 2:1; 0.1 para un split inverso 1:10. El costo total no cambia.</p>}
      {error && <p role="alert" className="notice warn">{error}</p>}
      {done && <p role="status" className="notice">{done}</p>}
    </form>
  );
}
