import { useRouter } from "next/navigation";
import { useCallback } from "react";
import { ApiError, fmtMoney, plural, providerLabel } from "../lib/api";

export const ASSET_CLASSES = { STOCK: "Acciones", ADR: "ADR", ETF: "ETF", CRYPTO: "Cripto", CASH: "Efectivo", UNKNOWN: "Sin clasificar" };

export const pct = (v, d = 1) => (v == null ? "—" : `${(Number(v) * 100).toFixed(d)}%`);
export const usd = (v) => fmtMoney(v, "USD");

export function useGuard() {
  const router = useRouter();
  return useCallback(
    (err) => {
      if (err instanceof ApiError && (err.status === 401 || err.status === 403)) {
        router.replace("/login");
        return true;
      }
      return false;
    },
    [router],
  );
}

export function Stat({ label, value, sub }) {
  return (
    <div className="card stat">
      <span className="label">{label}</span>
      <strong>{value}</strong>
      {sub && <span className="sub">{sub}</span>}
    </div>
  );
}

const CHART_COLORS = [1, 2, 3, 4, 5, 6, 7].map((n) => `var(--cat-${n})`).concat("var(--cat-rest)");

export function WeightTable({ title, column, groups, chart = false, note, compact = false, labels = {} }) {
  const entries = Object.entries(groups);
  const color = (i) => CHART_COLORS[Math.min(i, CHART_COLORS.length - 1)];
  const parts = entries.filter(([, v]) => Number(v.weight) > 0);
  return (
    <section className="intel-weight card">
      <h3>{title}</h3>
      {note && <p className="muted small">{note}</p>}
      {chart && parts.length > 1 && <div className="alloc-bar" aria-hidden="true">
        {entries.map(([k, v], i) => Number(v.weight) > 0 && <span key={k} style={{ flexGrow: Number(v.weight), background: color(i) }} />)}
      </div>}
    <div className={`tablewrap${compact ? " intel-issuer-table" : ""}`} tabIndex={compact ? 0 : undefined} role={compact ? "region" : undefined} aria-label={compact ? "Tabla de emisoras con desplazamiento" : undefined}>
      <table>
        <caption className="sr">{title}</caption>
        <thead><tr><th scope="col">{column}</th><th scope="col" className="num">Valor</th><th scope="col" className="num">Peso</th></tr></thead>
        <tbody>
          {entries.map(([k, v], i) => (
            <tr key={k}><th scope="row">{chart && <span className="intel-swatch" aria-hidden="true" style={{ backgroundColor: color(i) }} />}{labels[k] ?? k}{v.tickers && k !== "CASH" && <small className="src">{v.tickers.join(", ")}</small>}</th><td className="num">{usd(v.value)}</td><td className="num">{pct(v.weight)}</td></tr>
          ))}
        </tbody>
      </table>
    </div>
    </section>
  );
}

export function Notes({ items }) {
  const list = (items ?? []).filter(Boolean);
  if (!list.length) return null;
  return (
    <div className="card">
      <h2>Avisos</h2>
      <ul className="pending-list">{list.map((w) => (<li key={w}>{w}</li>))}</ul>
    </div>
  );
}

export function Provenance({ data }) {
  if (!data?.provenance) return null;
  const { prices = [], cash_reports: cash = [] } = data.provenance;
  const missingCash = cash.filter((c) => !c.available);
  const stalePrices = prices.filter((p) => p.age_hours != null && p.age_hours > 48);
  return <div className="intel-provenance-wrap">
    {missingCash.length > 0 && <p className="notice warn" role="note">Efectivo incompleto: {missingCash.map((c) => c.account).join(", ")} sin saldo reportado. Los totales pueden ser parciales.</p>}
    {stalePrices.length > 0 && <p className="notice warn" role="note">Hay {plural(stalePrices.length, "precio", "precios")} con más de 48 horas. Revisa la fecha antes de interpretar el análisis.</p>}
    <details className="card intel-provenance"><summary>Fuentes y antigüedad de los datos</summary>
    <p className="muted small">Precios observados, no tiempo real. El efectivo procede del último reporte disponible y no incorpora movimientos posteriores.</p>
    {prices.length > 0 && <ul>{prices.map((p, i) => <li key={`${p.ticker}-${p.account}-${i}`}>{p.ticker} · {p.account}: {p.provider ? providerLabel(p.provider) : "sin precio"}{p.age_hours != null ? ` · hace ${p.age_hours} h` : ""}</li>)}</ul>}
    {cash.length > 0 && <><h3>Efectivo reportado</h3><ul>{cash.map((c, i) => <li key={`${c.account}-${i}`}>{c.account}: {c.available ? `${c.source} · ${new Date(c.observed_at).toLocaleString("es-MX")} · ${c.currency}` : "sin saldo reportado"}</li>)}</ul></>}
    {data.fx && <p className="muted small">Tipo de cambio {data.fx.pair}: {providerLabel(data.fx.provider)} · hace {data.fx.age_hours} h.</p>}
    </details></div>;
}
