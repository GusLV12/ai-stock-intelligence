"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { api, fmtAge, fmtAmount, fmtGain, fmtQty, fmtSigned, providerLabel, signClass } from "./lib/api";
import { ColumnPicker, useColumns } from "./lib/columns";
import Icon from "./lib/Icon";
import Live from "./lib/Live";
import { downloadCsv } from "./lib/csv";
import { SortHead, sortRows, useSort } from "./lib/Sortable";
import Value from "./lib/Value";
import { recoverText } from "./PriceRange";

const Source = ({ p, className = "" }) => <small className={`src ${className}`}>{providerLabel(p.price_provider)} · {fmtAge(p.price_age_hours)}</small>;

/* `cell(posición, { currency, origin, shared })`. `fixed` no se puede quitar, `extra` empieza oculta, `range` sale de /price-range y
   `csv` es la cifra que se descarga cuando no es la misma por la que se ordena. */
const COLUMNS = [
  { key: "ticker", label: "Emisora", text: true, fixed: true },
  { key: "sector", label: "Sector", text: true, wide: true, extra: true, range: true, cell: (p) => p.sector ?? "—" },
  { key: "quantity", label: "Títulos", wide: true, cell: (p) => fmtQty(p.quantity) },
  { key: "average_cost", label: "Costo prom.", wide: true, cell: (p, { currency }) => fmtAmount(p.average_cost, currency) },
  { key: "cost_basis", label: "Costo total", wide: true, extra: true, cell: (p, { currency }) => fmtAmount(p.cost_basis, currency) },
  { key: "market_price", label: "Precio", wide: true, cell: (p, { currency, origin, shared }) => <>
    <Live value={p.market_price} scope={origin}>{fmtAmount(p.market_price, currency)}</Live>
    {!shared && p.price_provider && <Source p={p} />}
  </> },
  { key: "day_change_pct", label: "Día", wide: true, signed: true, cell: (p) => fmtSigned(p.day_change_pct, "%") },
  { key: "day_change", label: "Cambio del día", wide: true, extra: true, signed: true, cell: (p, { currency }) => fmtGain(p.day_change, currency) },
  { key: "from_high_pct", label: "Desde su máximo", wide: true, extra: true, range: true, cell: (p) => fmtSigned(p.from_high_pct, "%") },
  { key: "to_break_even_pct", label: "Recuperas tu costo en", wide: true, extra: true, range: true, csv: "break_even",
    cell: (p, { currency }) => (p.break_even == null ? "—" : <>{fmtAmount(p.break_even, currency)}<small className="src">{recoverText(p)}</small></>) },
  { key: "market_value", label: "Valor", fixed: true, cell: (p, { currency, origin, shared }) => <>
    <Live value={p.market_value} scope={origin}>{fmtAmount(p.market_value, currency)}</Live>
    <small className="src col-narrow"><span className="nowrap">{fmtQty(p.quantity)}</span> <span className="nowrap">× {fmtAmount(p.market_price, currency)}</span></small>
    <small className="src col-narrow">costo {fmtAmount(p.average_cost, currency)}</small>
    {p.day_change_pct != null && <small className="src col-narrow nowrap">día {fmtSigned(p.day_change_pct, "%")}</small>}
    {!shared && p.price_provider && <Source p={p} className="col-narrow" />}
  </> },
  { key: "unrealized_pnl", label: "Ganancia", fixed: true, signed: true, cell: (p, { currency }) => <>
    <Value>{fmtGain(p.unrealized_pnl, currency)}</Value>
    <small className="col-narrow">{fmtSigned(p.unrealized_pct, "%")}</small>
  </> },
  { key: "unrealized_pct", label: "Ganancia %", wide: true, signed: true, cell: (p) => fmtSigned(p.unrealized_pct, "%") },
  { key: "weight_pct", label: "Peso", cell: (p) => (p.weight_pct == null ? "—" : `${p.weight_pct}%`) },
];
const DEFAULT_SORT = { key: "market_value", dir: "desc" };

/** Rango y sector de cada emisora; solo se piden si alguna columna elegida los usa. */
function useRanges(needed, version) {
  const [state, setState] = useState({ rows: [] });
  useEffect(() => {
    if (!needed) return undefined;
    let alive = true;
    api("/api/v1/portfolio/price-range")
      .then((d) => { if (alive) setState({ rows: d.rows }); })
      .catch((e) => { if (alive) setState((old) => ({ ...old, error: e.message })); });
    return () => { alive = false; };
  }, [needed, version]);
  return state;
}

export default function PositionsTable({ positions, currency, origin, version }) {
  const [chosen, toggle] = useSort(DEFAULT_SORT.key);
  const picker = useColumns("posiciones", COLUMNS);
  const { shown } = picker;
  const { rows: ranges, error } = useRanges(shown.some((c) => c.range), version);
  // Si todos los precios comparten origen y hora se dice una sola vez; si no, cada fila lleva el suyo.
  const origins = new Set(positions.map((p) => `${p.price_provider}|${p.price_observed_at}`));
  const shared = origins.size === 1 && positions[0].price_provider ? positions[0] : null;
  const context = { currency, origin, shared };

  const found = useMemo(() => new Map(ranges.filter((r) => r.currency === currency).map((r) => [r.ticker, r])), [ranges, currency]);
  const full = positions.map((p) => {
    const r = found.get(p.ticker);
    return r ? { ...p, sector: r.sector, from_high_pct: r.reason ? null : r.from_high_pct, break_even: r.break_even, to_break_even_pct: r.to_break_even_pct } : p;
  });
  // No se ordena por una columna que ya no se ve.
  const sort = shown.some((c) => c.key === chosen.key) ? chosen : DEFAULT_SORT;
  const rows = sortRows(full, sort, COLUMNS);
  const download = () => downloadCsv("posiciones.csv", [[...shown.map((c) => c.label), "Moneda", "Precio del"], ...rows.map((p) => [...shown.map((c) => p[c.csv ?? c.key]), currency, p.price_observed_at])]);

  return (
    <section className="data-table" aria-labelledby="positions-title">
      <div className="data-table-head">
        <h2 id="positions-title">Posiciones</h2>
        <p className="muted small">
          {positions.length} {positions.length === 1 ? "emisora" : "emisoras"} · importes en {currency}
          {shared && ` · precios: ${providerLabel(shared.price_provider)}, hace ${fmtAge(shared.price_age_hours)}`}
        </p>
        <button type="button" className="ghost table-download" onClick={download}><Icon name="download" /> Descargar CSV</button>
      </div>
      <ColumnPicker columns={COLUMNS} picker={picker} />
      {error && shown.some((c) => c.range) && <p className="notice warn" role="status">No se pudieron cargar el sector y el rango de precio: {error}</p>}
      <div className="tablewrap">
        <table aria-labelledby="positions-title">
          <SortHead columns={shown} sort={sort} onSort={toggle} />
          <tbody>
            {rows.map((p, index) => (
              <tr key={`${p.ticker}-${index}`}>
                <th scope="row"><Link href={`/accion/${encodeURIComponent(p.ticker)}`}>{p.ticker}</Link>{p.split_ratio && <small className="src">Ajustada por un split posterior al reporte</small>}</th>
                {shown.filter((c) => c.cell).map((c) => (
                  <td key={c.key} className={`${c.text ? "" : "num"}${c.wide ? " col-wide" : ""}${c.signed ? ` ${signClass(p[c.key])}` : ""}`}>{c.cell(p, context)}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
