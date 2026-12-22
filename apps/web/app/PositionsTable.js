"use client";

import Link from "next/link";
import { useState } from "react";
import { fmtAge, fmtNumber, fmtQty, fmtSigned, providerLabel, signClass } from "./lib/api";
import Live from "./lib/Live";
import Value from "./lib/Value";

const COLUMNS = [
  { key: "ticker", label: "Emisora", text: true },
  { key: "quantity", label: "Títulos", wide: true },
  { key: "average_cost", label: "Costo prom.", wide: true },
  { key: "market_price", label: "Precio", wide: true },
  { key: "market_value", label: "Valor" },
  { key: "unrealized_pnl", label: "Ganancia" },
  { key: "unrealized_pct", label: "Ganancia %", wide: true },
  { key: "weight_pct", label: "Peso" },
];

/** Lo que no tiene dato va siempre al final, sin importar el sentido del orden. */
function sortPositions(positions, { key, dir }) {
  const sign = dir === "asc" ? 1 : -1;
  return [...positions].sort((a, b) => {
    if (key === "ticker") return sign * a.ticker.localeCompare(b.ticker, "es-MX");
    if (a[key] == null || b[key] == null) return (a[key] == null) - (b[key] == null);
    return sign * (Number(a[key]) - Number(b[key]));
  });
}

export default function PositionsTable({ positions, currency, origin }) {
  const [sort, setSort] = useState({ key: "market_value", dir: "desc" });
  // Si todos los precios comparten origen y hora se dice una sola vez; si no, cada fila lleva el suyo.
  const origins = new Set(positions.map((p) => `${p.price_provider}|${p.price_observed_at}`));
  const shared = origins.size === 1 && positions[0].price_provider ? positions[0] : null;

  function toggle(column) {
    setSort((old) =>
      old.key === column.key
        ? { key: column.key, dir: old.dir === "asc" ? "desc" : "asc" }
        : { key: column.key, dir: column.text ? "asc" : "desc" },
    );
  }

  return (
    <section className="data-table" aria-labelledby="positions-title">
      <div className="data-table-head">
        <h2 id="positions-title">Posiciones</h2>
        <p className="muted small">
          {positions.length} {positions.length === 1 ? "emisora" : "emisoras"} · importes en {currency}
          {shared && ` · precios: ${providerLabel(shared.price_provider)}, hace ${fmtAge(shared.price_age_hours)}`}
        </p>
      </div>
      <div className="tablewrap">
        <table aria-labelledby="positions-title">
          <thead>
            <tr>
              {COLUMNS.map((c) => {
                const active = sort.key === c.key;
                return (
                  <th
                    key={c.key}
                    scope="col"
                    className={`${c.text ? "" : "num"}${c.wide ? " col-wide" : ""}`}
                    aria-sort={active ? (sort.dir === "asc" ? "ascending" : "descending") : undefined}
                  >
                    <button type="button" className="sort" onClick={() => toggle(c)}>
                      {c.label}
                      <svg viewBox="0 0 10 6" aria-hidden="true" data-dir={active ? sort.dir : undefined}>
                        <path d="M1 1l4 4 4-4" />
                      </svg>
                    </button>
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody>
            {sortPositions(positions, sort).map((p, index) => (
              <tr key={`${p.ticker}-${index}`}>
                <th scope="row"><Link href={`/accion/${encodeURIComponent(p.ticker)}`}>{p.ticker}</Link>{p.split_ratio && <small className="src">Ajustada por un split posterior al reporte</small>}</th>
                <td className="num col-wide">{fmtQty(p.quantity)}</td>
                <td className="num col-wide">{fmtNumber(p.average_cost)}</td>
                <td className="num col-wide">
                  <Live value={p.market_price} scope={origin}>{fmtNumber(p.market_price)}</Live>
                  {!shared && p.price_provider && (
                    <small className="src">{providerLabel(p.price_provider)} · {fmtAge(p.price_age_hours)}</small>
                  )}
                </td>
                <td className="num">
                  <Live value={p.market_value} scope={origin}>{fmtNumber(p.market_value)}</Live>
                  <small className="src col-narrow"><span className="nowrap">{fmtQty(p.quantity)}</span> <span className="nowrap">× {fmtNumber(p.market_price)}</span></small>
                  <small className="src col-narrow">costo {fmtNumber(p.average_cost)}</small>
                  {!shared && p.price_provider && (
                    <small className="src col-narrow">{providerLabel(p.price_provider)} · {fmtAge(p.price_age_hours)}</small>
                  )}
                </td>
                <td className={`num ${signClass(p.unrealized_pnl)}`}>
                  <Value>{fmtSigned(p.unrealized_pnl)}</Value>
                  <small className="col-narrow"><Value>{fmtSigned(p.unrealized_pct, "%")}</Value></small>
                </td>
                <td className={`num col-wide ${signClass(p.unrealized_pct)}`}>
                  <Value>{fmtSigned(p.unrealized_pct, "%")}</Value>
                </td>
                <td className="num">{p.weight_pct == null ? "—" : `${p.weight_pct}%`}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
