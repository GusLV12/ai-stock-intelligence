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

const DEBT = (r) => (r.bank ? "banco" : r.debt_uncovered ? "sin ganancia para pagarla" : r.debt_years == null ? "—" : Number(r.debt_years) === 0 ? "no debe" : Number(r.debt_years) < 0.05 ? "casi nada" : `${times(r.debt_years)} años`);
const names = new Intl.ListFormat("es-MX");

/** Una frase con lo que resalta de la deuda: quiénes no deben, quién debe más y quién no genera para pagarla. */
function debtSummary(rows) {
  const measured = rows.filter((r) => r.debt_years != null || r.debt_uncovered);
  if (!measured.length) return null;
  const free = measured.filter((r) => Number(r.debt_years) === 0 && !r.debt_uncovered).length;
  const top = measured.filter((r) => Number(r.debt_years) > 0).sort((a, b) => b.debt_years - a.debt_years)[0];
  const uncovered = measured.filter((r) => r.debt_uncovered).map((r) => r.ticker);
  return [
    `${free} de ${measured.length} tienen más efectivo que deuda.`,
    top && `La que más debe para lo que gana es ${top.ticker}: ${times(top.debt_years)} años de lo que genera al operar.`,
    uncovered.length > 0 && `${names.format(uncovered)} ${uncovered.length > 1 ? "deben y no generan" : "debe y no genera"} ganancia al operar.`,
  ].filter(Boolean).join(" ");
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
  const debt = debtSummary(d.rows);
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
      {debt && <section className="card" aria-labelledby="profile-solidity">
        <h3 id="profile-solidity">Solidez de cada empresa</h3>
        <p>{debt}</p>
        <div className="data-table"><div className="tablewrap">
          <table className="profile-table">
            <caption className="sr">Margen, ROIC, deuda y pagos a un año de cada empresa</caption>
            <thead><tr><th scope="col">Emisora</th><th scope="col" className="num">Margen</th><th scope="col" className="num">ROIC</th><th scope="col" className="num">Deuda</th><th scope="col" className="num col-wide">Para pagar lo de un año</th></tr></thead>
            <tbody>{d.rows.map((r) => <tr key={r.ticker}>
              <th scope="row"><Link href={`/accion/${encodeURIComponent(r.ticker)}`}>{r.ticker}</Link></th>
              <td className="num">{pct(r.operating_margin)}</td>
              <td className="num">{pct(r.roic)}</td>
              <td className="num">{DEBT(r)}</td>
              <td className="num col-wide">{r.current_ratio == null ? "—" : `${Number(r.current_ratio).toFixed(2)} por cada 1.00`}</td>
            </tr>)}</tbody>
          </table>
        </div></div>
        <p className="muted small">Margen es lo que queda de cada venta después de operar; ROIC, lo que gana al año por lo invertido en el negocio. La deuda, menos el efectivo, va en años de EBITDA: lo que genera al operar antes de intereses, impuestos y depreciación. No resta las inversiones de corto plazo, así que exagera la de empresas que guardan ahí su dinero. Compara empresas del mismo giro: una tienda puede vivir con menos de 1.00 para pagar lo de un año.</p>
      </section>}
      <Notes items={[
        d.excluded.length > 0 && `Sin precio o sin conversión a USD, quedan fuera: ${d.excluded.join(", ")}.`,
        d.sources.length > 0 && `Resultados de ${d.sources.map(providerLabel).join(", ")}. El P/E y el P/S usan los últimos 12 meses, o el último año fiscal si no se conocen; el dato más antiguo es del ${fmtDay(d.oldest_period)}. El crecimiento y la solidez usan años fiscales completos.`,
        "El P/E de la cartera junta las utilidades de todas tus empresas y resta las pérdidas; no es el promedio de sus P/E.",
        momentum.from && `El impulso va del ${fmtDay(momentum.from)} al ${fmtDay(momentum.to)}, con dividendos. Es lo que hicieron las acciones que tienes hoy, no tu ganancia, y no predice lo que harán.`,
        "Los promedios se ponderan por el valor de cada posición y solo salen si cubren al menos tres cuartas partes de tus acciones.",
      ]} />
      <Provenance data={d} />
    </div>
  );
}
