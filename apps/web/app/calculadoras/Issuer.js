"use client";

import { useEffect, useState } from "react";
import { api, fmtAmount, fmtDay, fmtNumber, plural, providerLabel } from "../lib/api";

// Dato por acción que puede servir de base; cada uno va con su propio múltiplo.
const BASES = {
  pe: { base: "Utilidad por acción", multiple: "P/E", growth: ["net_income_growth", "la utilidad"] },
  p_fcf: { base: "Flujo libre por acción", multiple: "P/FCF", growth: ["fcf_growth", "el flujo libre"] },
  p_s: { base: "Ventas por acción", multiple: "P/S", growth: ["revenue_growth", "los ingresos"] },
  p_b: { base: "Valor en libros por acción", multiple: "P/B" },
};
const MIN_PEERS = 3;
const tickerOf = (i) => i.identifiers?.find((x) => x.kind === "TICKER")?.value ?? "";

function median(values) {
  const s = [...values].sort((a, b) => a - b), half = Math.floor(s.length / 2);
  return s.length % 2 ? s[half] : (s[half - 1] + s[half]) / 2;
}

/** Datos guardados de una emisora para la proyección. Llena solo el precio y la base por acción: el crecimiento, los años y
 * el múltiplo de salida son supuestos del usuario, y aquí solo se le dan referencias. */
export default function Issuer({ asked, onFill }) {
  const [list, setList] = useState([]);
  const [query, setQuery] = useState(asked);
  const [data, setData] = useState(null);
  const [key, setKey] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(Boolean(asked));

  async function load(symbol, instruments) {
    const ticker = symbol.trim().toUpperCase();
    setMessage(""); setData(null);
    const found = instruments.find((i) => tickerOf(i) === ticker);
    if (!found) { setBusy(false); setMessage(ticker ? `No encontré ${ticker} en tu catálogo.` : "Escribe un símbolo."); return; }
    setBusy(true);
    try {
      const inputs = await api(`/api/v1/fundamentals/${found.id}/fair-value-inputs`);
      const first = Object.keys(BASES).find((k) => inputs.metrics?.[k] != null);
      if (inputs.reason || !first) setMessage(`${ticker}: ${inputs.reason ?? "sin un dato por acción positivo del que partir."}`);
      else { setData({ ...inputs, ticker }); choose(first, inputs); }
    } catch (e) { setMessage(e.message); }
    setBusy(false);
  }
  function choose(next, inputs = data) {
    setKey(next);
    onFill({ buy_price: inputs.price.value, fundamental_initial: inputs.metrics[next] }, inputs.currency);
  }
  useEffect(() => {
    let alive = true;
    api("/api/v1/instruments").then((d) => {
      if (!alive) return;
      const rows = Array.isArray(d) ? d : d.results ?? [];
      setList(rows);
      if (asked) load(asked, rows);
    }).catch((e) => { if (alive) { setBusy(false); setMessage(`No se pudieron cargar las emisoras: ${e.message}`); } });
    return () => { alive = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- solo al abrir la pantalla
  }, []);

  const base = BASES[key];
  const grew = data && base?.growth && data[base.growth[0]];
  const peers = data ? data.peers.filter((p) => p[key] != null) : [];
  return <div className="card form" role="group" aria-label="Datos de una emisora">
    <form className="row-actions" onSubmit={(e) => { e.preventDefault(); load(query, list); }}>
      <label className="field"><span>Traer los datos de una emisora</span>
        <input value={query} onChange={(e) => setQuery(e.target.value)} list="calc-issuers" placeholder="NVDA" autoComplete="off" /></label>
      <datalist id="calc-issuers">{list.map((i) => tickerOf(i) && <option key={i.id} value={tickerOf(i)}>{i.name}</option>)}</datalist>
      <button type="submit" className="ghost" style={{ alignSelf: "flex-end" }} disabled={busy}>{busy ? "Cargando…" : "Traer datos"}</button>
    </form>
    {message && <p className="notice warn" role="status">{message}</p>}
    {data && base && <>
      <label className="field"><span>Partir de</span>
        <select value={key} onChange={(e) => choose(e.target.value)}>
          {Object.entries(BASES).filter(([k]) => data.metrics[k] != null).map(([k, b]) => <option key={k} value={k}>{b.base} ({b.multiple})</option>)}
        </select></label>
      <ul className="pending-list">
        <li>{data.ticker} vale {fmtAmount(data.price.value, data.currency)} ({providerLabel(data.price.provider)}, {fmtDay(data.price.date)}) y su {base.multiple} es {fmtNumber(Number(data.price.value) / Number(data.metrics[key]))}.</li>
        {peers.length >= MIN_PEERS && <li>Mediana de {plural(peers.length, "parecida", "parecidas")}: {base.multiple} de {fmtNumber(median(peers.map((p) => Number(p[key]))))}.</li>}
        {grew && <li>Cambio de {base.growth[1]} de la empresa entre {grew.from} y {grew.to}: {grew.pct}% por año. No significa que vaya a repetirse.</li>}
        {data.dividend_12m != null && Number(data.dividend_12m) > 0 && <li>Pagó {fmtAmount(data.dividend_12m, data.currency)} de dividendos por acción en 12 meses.</li>}
      </ul>
      <p className="muted small">Ejercicio {data.fiscal_year}, cerrado el {fmtDay(data.period_end)}; fuente: {providerLabel(data.source)}. {data.notes.join(" ")} Se llenaron el precio y la base por acción; el crecimiento, los años y el múltiplo de salida los pones tú.</p>
    </>}
  </div>;
}
