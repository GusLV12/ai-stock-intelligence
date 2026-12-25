"use client";

import { useState } from "react";
import { api } from "../lib/api";

export const TYPES = { BUY: "Compra", SELL: "Venta", DIVIDEND: "Dividendo", WITHHOLDING: "Retención", DEPOSIT: "Depósito", WITHDRAWAL: "Retiro", SPLIT: "Split" };
const EMPTY = { ticker: "", quantity: "", price: "", fees: "", amount: "", ratio: "" };

export default function MovimientoForm({ accounts, onSaved }) {
  const [account, setAccount] = useState("");
  const [type, setType] = useState("BUY");
  const [date, setDate] = useState("");
  const [values, setValues] = useState(EMPTY);
  const [allow, setAllow] = useState(false);
  const [farPrice, setFarPrice] = useState(null); // null: sin aviso; false: por confirmar; true: confirmado
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [done, setDone] = useState("");

  const selected = account || (accounts.length === 1 ? String(accounts[0].id) : "");
  const trade = type === "BUY" || type === "SELL";
  const cash = !trade && type !== "SPLIT";
  const withTicker = type !== "DEPOSIT" && type !== "WITHDRAWAL";
  const set = (name) => (event) => {
    setValues((old) => ({ ...old, [name]: event.target.value }));
    if (name === "price" || name === "ticker") setFarPrice(null); // la confirmación vale solo para ese precio
  };

  async function submit(event) {
    event.preventDefault();
    setBusy(true); setError(""); setDone("");
    const body = { account: Number(selected), type, date, allow_identical: allow };
    if (withTicker) body.ticker = values.ticker.trim().toUpperCase();
    if (trade) Object.assign(body, { quantity: values.quantity, price: values.price, ...(values.fees && { fees: values.fees }), ...(farPrice && { confirm_price: true }) });
    if (cash) body.amount = values.amount;
    if (type === "SPLIT") body.ratio = values.ratio;
    try {
      await api("/api/v1/portfolio/movements/new", { method: "POST", body });
      setValues(EMPTY); setAllow(false); setFarPrice(null);
      setDone(`Movimiento registrado en el libro: ${TYPES[type].toLowerCase()}.`);
      onSaved();
    } catch (e) { setError(e.message); if (e.code === "far_price") setFarPrice(false); }
    finally { setBusy(false); }
  }

  const number = (name, label, required = true) => (
    <label className="field"><span>{label}</span><input type="number" step="any" min="0" inputMode="decimal" value={values[name]} onChange={set(name)} required={required} /></label>
  );

  return (
    <form className="card capture-form" aria-label="Capturar movimiento" onSubmit={submit}>
      <div className="capture-fields">
        <label className="field"><span>Movimiento</span><select value={type} onChange={(e) => { setType(e.target.value); setFarPrice(null); setError(""); setDone(""); }}>
          {Object.entries(TYPES).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
        </select></label>
        <label className="field"><span>Fecha</span><input type="date" value={date} onChange={(e) => { setDate(e.target.value); setFarPrice(null); }} required /></label>
        {withTicker && <label className="field"><span>Símbolo</span><input value={values.ticker} onChange={set("ticker")} maxLength={20} autoComplete="off" autoCapitalize="characters" required /></label>}
        {trade && <>{number("quantity", "Títulos")}{number("price", "Precio (USD)")}{number("fees", "Comisión (USD, opcional)", false)}</>}
        {cash && number("amount", "Importe (USD)")}
        {type === "SPLIT" && number("ratio", "Títulos nuevos por cada uno")}
        <label className="field"><span>Cuenta del movimiento</span><select value={selected} onChange={(e) => setAccount(e.target.value)} required>
          <option value="">Selecciona una cuenta</option>
          {accounts.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
        </select></label>
      </div>
      {type === "SPLIT" && <p className="muted small">Ejemplos: 2 para un split 2:1; 0.1 para un split inverso 1:10. El costo total no cambia.</p>}
      {error && <p role="alert" className="notice warn">{error}</p>}
      {done && <p role="status" className="notice">{done}</p>}
      <div className="row-actions">
        <button type="submit" disabled={busy}>{busy ? "Guardando…" : "Guardar movimiento"}</button>
        {farPrice !== null && <label className="check"><input type="checkbox" checked={farPrice} onChange={(e) => setFarPrice(e.target.checked)} /> El precio es correcto</label>}
        {type !== "SPLIT" && <label className="check"><input type="checkbox" checked={allow} onChange={(e) => setAllow(e.target.checked)} /> Registrar aunque sea idéntico a otro</label>}
      </div>
    </form>
  );
}
