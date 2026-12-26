"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api, fmtAmount, fmtDay, fmtSigned, plural, providerLabel, signClass } from "./lib/api";
import Icon from "./lib/Icon";
import { RangeBar } from "./PriceRange";

const URL = "/api/v1/portfolio/watchlist";

/** Emisoras que sigues sin tenerlas. `version` cambia con cada actualización del portafolio. */
export default function Watchlist({ version }) {
  const [rows, setRows] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    let alive = true;
    api(URL)
      .then((d) => { if (alive) { setRows(d.rows); setError(""); } })
      .catch((e) => { if (alive) setError(`No se pudo cargar lo que sigues: ${e.message}`); });
    return () => { alive = false; };
  }, [version]);

  async function change(work) {
    setBusy(true);
    setError("");
    try { await work(); }
    catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }

  function add(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const ticker = new FormData(form).get("ticker");
    change(async () => { setRows((await api(URL, { method: "POST", body: { ticker } })).rows); form.reset(); });
  }

  const remove = (row) => change(async () => {
    await api(`/api/v1/technical/watchlist/${row.instrument_id}`, { method: "DELETE" });
    setRows((old) => old.filter((r) => r.instrument_id !== row.instrument_id));
  });

  if (!rows && !error) return null;
  const priced = (rows ?? []).filter((r) => r.price != null);
  const days = [...new Set(priced.map((r) => r.date))].sort();
  const stale = priced.filter((r) => r.stale);
  const gaps = (rows ?? []).filter((r) => r.reason);
  const partial = priced.filter((r) => !r.reason && !r.complete);
  return (
    <section className="card watchlist" aria-labelledby="watchlist-title">
      <div>
        <h2 id="watchlist-title">En seguimiento</h2>
        <p className="muted small">Emisoras que quieres vigilar aunque no las tengas. No es una recomendación de compra.</p>
      </div>
      <form onSubmit={add}>
        <label htmlFor="watch-ticker">Símbolo</label>
        <input id="watch-ticker" name="ticker" required maxLength={20} autoCapitalize="characters" autoComplete="off" placeholder="Ej. COST" />
        <button type="submit" disabled={busy}><Icon name="star" /> {busy ? "Un momento…" : "Seguir"}</button>
      </form>
      {error && <p role="alert" className="error">{error}</p>}
      {rows?.length === 0 && <p className="muted">Aún no sigues ninguna. Escribe su símbolo o pulsa «Seguir» en la ficha de una acción.</p>}
      {rows?.length > 0 && <>
        <div className="data-table"><div className="tablewrap"><table>
          <caption className="sr">Emisoras en seguimiento con su último cierre</caption>
          <thead><tr>
            <th scope="col">Emisora</th><th scope="col" className="num">Cierre</th><th scope="col" className="num col-wide">Día</th><th scope="col" className="num">Desde el máximo</th>
            <th scope="col" className="num col-wide">Desde que la sigues</th><th scope="col"><span className="sr">Quitar</span></th>
          </tr></thead>
          <tbody>{rows.map((r) => (
            <tr key={r.instrument_id}>
              <th scope="row"><Link href={r.sheet ? `/accion/${encodeURIComponent(r.ticker)}` : `/tecnico?ticker=${encodeURIComponent(r.ticker)}`}>{r.ticker}</Link>{r.held && <small className="src">La tienes</small>}{r.alerts?.length > 0 && <small className="src">Alerta en {r.alerts.map((a) => fmtAmount(a, r.currency)).join(", ")}</small>}</th>
              <td className="num">{fmtAmount(r.price, r.currency)}{r.currency !== "USD" && r.price != null && <small className="src">{r.currency}</small>}
                {r.day_pct != null && <small className="src col-narrow nowrap">día {fmtSigned(r.day_pct, "%")}</small>}</td>
              <td className={`num col-wide ${signClass(r.day_pct)}`}>{fmtSigned(r.day_pct, "%")}</td>
              <td className="num">{r.reason ? "—" : fmtSigned(r.from_high_pct, "%")}<RangeBar place={r.place_pct} />
                {r.since_pct != null && <small className="src col-narrow">seguida <span className="nowrap">{fmtSigned(r.since_pct, "%")}</span></small>}</td>
              <td className={`num col-wide ${signClass(r.since_pct)}`}>{fmtSigned(r.since_pct, "%")}<small className="src">{fmtDay(r.followed_on)}</small></td>
              <td className="num"><button type="button" className="ghost symbol-star" disabled={busy} aria-label={`Dejar de seguir ${r.ticker}`} title="Dejar de seguir" onClick={() => remove(r)}><Icon name="star" size={18} filled /></button></td>
            </tr>
          ))}</tbody>
        </table></div></div>
        <p className="muted small">
          {days.length > 0 && `Cierres ${days.length === 1 ? `del ${fmtDay(days[0])}` : `entre el ${fmtDay(days[0])} y el ${fmtDay(days.at(-1))}`}, de ${[...new Set(priced.map((r) => providerLabel(r.provider)))].join(" y ")}; el máximo es el de 52 semanas. `}
          {stale.length > 0 && `Con cierres atrasados: ${stale.map((r) => `${r.ticker} (${fmtDay(r.date)})`).join(", ")}. `}
          {gaps.length > 0 && `Sin rango: ${gaps.map((r) => `${r.ticker} (${r.reason})`).join(", ")}. `}
          {partial.length > 0 && `Con menos de 52 semanas de historial: ${partial.map((r) => `${r.ticker} (desde el ${fmtDay(r.since)})`).join(", ")}. `}
          Sigues {plural(rows.length, "emisora", "emisoras")}. Se actualizan junto con los cierres de tu cartera, una vez por sesión.
        </p>
      </>}
    </section>
  );
}
