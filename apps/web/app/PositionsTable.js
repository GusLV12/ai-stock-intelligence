"use client";

import Link from "next/link";
import { fmtAge, fmtAmount, fmtGain, fmtQty, fmtSigned, providerLabel, signClass } from "./lib/api";
import Icon from "./lib/Icon";
import Live from "./lib/Live";
import { downloadCsv } from "./lib/csv";
import { SortHead, sortRows, useSort } from "./lib/Sortable";
import Value from "./lib/Value";

const COLUMNS = [
  { key: "ticker", label: "Emisora", text: true },
  { key: "quantity", label: "Títulos", wide: true },
  { key: "average_cost", label: "Costo prom.", wide: true },
  { key: "market_price", label: "Precio", wide: true },
  { key: "day_change_pct", label: "Día", wide: true },
  { key: "market_value", label: "Valor" },
  { key: "unrealized_pnl", label: "Ganancia" },
  { key: "unrealized_pct", label: "Ganancia %", wide: true },
  { key: "weight_pct", label: "Peso" },
];

export default function PositionsTable({ positions, currency, origin }) {
  const [sort, toggle] = useSort("market_value");
  // Si todos los precios comparten origen y hora se dice una sola vez; si no, cada fila lleva el suyo.
  const origins = new Set(positions.map((p) => `${p.price_provider}|${p.price_observed_at}`));
  const shared = origins.size === 1 && positions[0].price_provider ? positions[0] : null;

  const rows = sortRows(positions, sort, COLUMNS);
  const download = () => downloadCsv("posiciones.csv", [[...COLUMNS.map((c) => c.label), "Moneda", "Precio del"], ...rows.map((p) => [...COLUMNS.map((c) => p[c.key]), currency, p.price_observed_at])]);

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
      <div className="tablewrap">
        <table aria-labelledby="positions-title">
          <SortHead columns={COLUMNS} sort={sort} onSort={toggle} />
          <tbody>
            {rows.map((p, index) => (
              <tr key={`${p.ticker}-${index}`}>
                <th scope="row"><Link href={`/accion/${encodeURIComponent(p.ticker)}`}>{p.ticker}</Link>{p.split_ratio && <small className="src">Ajustada por un split posterior al reporte</small>}</th>
                <td className="num col-wide">{fmtQty(p.quantity)}</td>
                <td className="num col-wide">{fmtAmount(p.average_cost, currency)}</td>
                <td className="num col-wide">
                  <Live value={p.market_price} scope={origin}>{fmtAmount(p.market_price, currency)}</Live>
                  {!shared && p.price_provider && (
                    <small className="src">{providerLabel(p.price_provider)} · {fmtAge(p.price_age_hours)}</small>
                  )}
                </td>
                <td className={`num col-wide ${signClass(p.day_change_pct)}`}>{fmtSigned(p.day_change_pct, "%")}</td>
                <td className="num">
                  <Live value={p.market_value} scope={origin}>{fmtAmount(p.market_value, currency)}</Live>
                  <small className="src col-narrow"><span className="nowrap">{fmtQty(p.quantity)}</span> <span className="nowrap">× {fmtAmount(p.market_price, currency)}</span></small>
                  <small className="src col-narrow">costo {fmtAmount(p.average_cost, currency)}</small>
                  {p.day_change_pct != null && <small className="src col-narrow nowrap">día {fmtSigned(p.day_change_pct, "%")}</small>}
                  {!shared && p.price_provider && (
                    <small className="src col-narrow">{providerLabel(p.price_provider)} · {fmtAge(p.price_age_hours)}</small>
                  )}
                </td>
                <td className={`num ${signClass(p.unrealized_pnl)}`}>
                  <Value>{fmtGain(p.unrealized_pnl, currency)}</Value>
                  <small className="col-narrow">{fmtSigned(p.unrealized_pct, "%")}</small>
                </td>
                <td className={`num col-wide ${signClass(p.unrealized_pct)}`}>
                  {fmtSigned(p.unrealized_pct, "%")}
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
