"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api, fmtDay, providerLabel } from "../lib/api";
import Loading from "../lib/Loading";
import { ASSET_CLASSES, Notes, pct, Provenance, Stat, useGuard, WeightTable } from "./shared";

const signed = (v) => (v == null ? "—" : `${Number(v) > 0 ? "+" : ""}${pct(v)}`);
const times = (v) => (v == null ? "—" : Number(v).toFixed(1));

/** Por qué falta un promedio, o con qué parte de la cartera se calculó. */
function basis(metric) {
  if (metric.negative) return "tus empresas pierden dinero en conjunto";
  if (metric.value == null) return `faltan datos: solo cubre el ${pct(metric.coverage, 0)} de tus acciones`;
  return metric.missing.length ? `sin ${metric.missing.join(", ")}` : "con todas tus acciones";
}

/** Dónde están, de qué tamaño son y qué tan caras o rápidas van las empresas que se tienen. */
export default function Profile() {
  const guard = useGuard();
  const [state, setState] = useState({ status: "loading" });
  useEffect(() => {
    let alive = true;
    api("/api/v1/portfolio/profile")
      .then((data) => { if (alive) setState({ status: "ready", data }); })
      .catch((err) => { if (alive && !guard(err)) setState({ status: "error", message: err.message }); });
    return () => { alive = false; };
  }, [guard]);

  if (state.status === "loading") return <Loading rows={[112, 240, 300]} />;
  if (state.status === "error") return <p role="alert" className="error">{state.message}</p>;
  const d = state.data;
  if (!d.evaluable) return <div className="card empty"><h2>Sin posiciones valoradas</h2><p>{d.note}</p></div>;
  const { growth, momentum } = d;
  return (
    <div className="stack">
      <header>
        <h2>Perfil de tu cartera</h2>
        <p className="muted small">Describe las empresas que tienes hoy. No dice si conviene comprar o vender.</p>
      </header>
      {d.rows.length > 0 && <div className="stats">
        <Stat label="P/E de tus acciones" value={times(d.pe.value)} sub={`años de utilidades que pagas · ${basis(d.pe)}`} />
        <Stat label="P/S de tus acciones" value={times(d.ps.value)} sub={`veces sus ventas · ${basis(d.ps)}`} />
        <Stat label="Crecimiento de ingresos" value={signed(growth.value)} sub={growth.top ? `último año; ${growth.top.ticker} sola aporta ${(Number(growth.top.points) * 100).toFixed(1)} puntos · ${basis(growth)}` : basis(growth)} />
        <Stat label="Impulso (12 meses sin el último)" value={signed(momentum.value)} sub={`${momentum.index_value != null && momentum.value != null ? `S&P 500 (${momentum.index}): ${signed(momentum.index_value)} · ` : ""}${basis(momentum)}`} />
      </div>}
      <div className="intel-exposure-grid">
        <WeightTable title="Por país" column="País" groups={d.by_country} labels={ASSET_CLASSES} chart note="País de la sede principal, no de dónde vienen sus ventas. Los fondos no se reparten." />
        <WeightTable title="Por tamaño" column="Tamaño" groups={d.by_size} labels={ASSET_CLASSES} chart note="Valor de mercado en dólares: muy grandes, desde 200 mil millones; grandes, desde 10 mil; medianas, desde 2 mil." />
      </div>
      {d.rows.length > 0 && <section className="card" aria-labelledby="profile-companies">
        <h3 id="profile-companies">Empresa por empresa</h3>
        <div className="tablewrap">
          <table className="profile-table">
            <caption className="sr">Valor, crecimiento e impulso de cada empresa</caption>
            <thead><tr><th scope="col">Emisora</th><th scope="col" className="num">P/E</th><th scope="col" className="num">Ingresos</th><th scope="col" className="num">Impulso</th></tr></thead>
            <tbody>{d.rows.map((r) => <tr key={r.ticker}>
              <th scope="row"><Link href={`/accion/${encodeURIComponent(r.ticker)}`}>{r.ticker}</Link><small className="src">{pct(r.weight)}</small></th>
              <td className="num">{r.loss ? "pierde" : times(r.pe)}</td>
              <td className="num">{signed(r.growth)}</td>
              <td className="num">{signed(r.momentum)}</td>
            </tr>)}</tbody>
          </table>
        </div>
      </section>}
      <Notes items={[
        d.excluded.length > 0 && `Sin precio o sin conversión a USD, quedan fuera: ${d.excluded.join(", ")}.`,
        d.sources.length > 0 && `Resultados anuales de ${d.sources.map(providerLabel).join(", ")}; el ejercicio más antiguo cerró el ${fmtDay(d.oldest_period)}. No son los últimos doce meses.`,
        "El P/E de la cartera junta las utilidades de todas tus empresas y resta las pérdidas; no es el promedio de sus P/E.",
        momentum.from && `El impulso va del ${fmtDay(momentum.from)} al ${fmtDay(momentum.to)}, con dividendos. Es lo que hicieron las acciones que tienes hoy, no tu ganancia, y no predice lo que harán.`,
        "Los promedios se ponderan por el valor de cada posición y solo salen si cubren al menos tres cuartas partes de tus acciones.",
      ]} />
      <Provenance data={d} />
    </div>
  );
}
