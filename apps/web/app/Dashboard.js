"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";
import { api, ApiError, fmtAge, fmtAmount, fmtDate, fmtDateTime, fmtDay, fmtGain, fmtMoney, fmtQty, fmtSigned, plural, providerLabel, signClass } from "./lib/api";
import { MotionPanel } from "./lib/Motion";
import Icon from "./lib/Icon";
import Live from "./lib/Live";
import Value from "./lib/Value";
import Attention, { useAttention } from "./Attention";
import BackupNotice from "./BackupNotice";
import GbmImport from "./GbmImport";
import PositionsTable from "./PositionsTable";
import DividendIncome from "./DividendIncome";
import PriceRange from "./PriceRange";
import StockResults, { useStockResults } from "./StockResults";
import ValueHistory from "./ValueHistory";
import YearByYear from "./YearByYear";
import Watchlist from "./Watchlist";

const STALE_HOURS = 48;
const MARKET_REFRESH_MS = 5 * 60 * 1000;

/** Secciones de la pantalla; van en la dirección (`?ver=`) para que recargar o enlazar abra la misma. */
const VIEWS = [["posiciones", "Posiciones"], ["rendimiento", "Rendimiento"], ["dividendos", "Dividendos y depósitos"], ["gbm", "Importar y exportar GBM"]];

function Figure({ label, value, sub, tone }) {
  return (
    <div className="portfolio-figure">
      <dt>{label}</dt>
      <dd className={tone ?? ""}><Value>{value}</Value></dd>
      {sub && <dd className="portfolio-figure-sub">{sub}</dd>}
    </div>
  );
}

const withUnit = (value, currency) => (value === "—" ? value : `${value} ${currency}`);

/** Todo lo ganado según el libro. La ganancia no realizada sola parece una pérdida cuando lo ganado en ventas la supera. */
function TotalGain({ results: { totals, money, splits }, currency }) {
  if (!money) return null;
  return (
    <Figure
      label="Ganancia total"
      value={withUnit(fmtGain(totals.total, currency), currency)}
      sub={totals.total == null ? (splits?.length ? "Falta aclarar un split." : "Falta algún precio.") : `${money.gain_pct != null ? `${fmtSigned(money.gain_pct, "%")} de lo que has metido; ` : ""}con ventas y dividendos`}
      tone={signClass(totals.total)}
    />
  );
}

function Invested({ money, currency }) {
  if (!money) return null;
  const extra = Number(money.unrecorded) > 0;
  return (
    <Figure
      label="Has metido"
      value={money.invested == null ? "No evaluable" : `${extra ? "≈ " : ""}${withUnit(fmtAmount(money.invested, currency), currency)}`}
      sub={money.reason ?? `depósitos menos retiros${extra ? "; una parte es estimada" : ""}`}
    />
  );
}

/** De dónde sale lo que has metido; va en el detalle porque no cambia de un día a otro. */
function investedNote(money, currency) {
  if (!money || money.reason) return "";
  return [
    Number(money.unrecorded) > 0 && `Lo que has metido incluye ${fmtAmount(money.unrecorded, currency)} estimados: tus compras superan los depósitos registrados, que llegan al ${fmtDate(money.to)}.`,
    money.recorded_mxn != null && `Lo registrado son ${fmtAmount(money.recorded_mxn, "MXN")} MXN al FIX de cada día.`,
  ].filter(Boolean).join(" ");
}

/** Cuánto movió la última sesión a los títulos que tienes; si falta un cierre no da un total a medias. */
function DayFigure({ day, currency }) {
  if (!day) return null;
  const { missing } = day;
  const names = missing.length > 3 ? `${missing.slice(0, 3).join(", ")} y ${missing.length - 3} más` : missing.join(", ");
  return (
    <Figure
      label="Cambio del día"
      value={day.change == null ? "No evaluable" : `${fmtGain(day.change, currency)} ${currency}`}
      sub={day.change == null
        ? `Falta un cierre comparable de ${names}.`
        : `${day.pct != null ? `${fmtSigned(day.pct, "%")} · ` : ""}${fmtDay(day.date)}, frente al cierre del ${fmtDay(day.against)}`}
      tone={signClass(day.change)}
    />
  );
}

/** Lo que se mira a diario en una franja, para que las posiciones queden a la vista; lo que lo compone va plegado. */
function Summary({ data, currency, results }) {
  const t = data.totals_by_currency[currency];
  const perf = data.performance?.[currency];
  const fx = currency === "USD" ? data.fx : null;
  const inMxn = fx?.total_value_mxn != null;
  const total = inMxn ? fx.total_value_mxn : t.total_value ?? t.market_value;
  const realized = t.realized_pnl ?? results?.totals.realized;
  const [now] = useState(() => Date.now());
  const fxAge = inMxn ? (now - new Date(fx.observed_at).getTime()) / 3_600_000 : 0;
  const note = investedNote(results?.money, currency);
  const missing = [
    data.unpriced_positions > 0 && "hay posiciones sin precio",
    data.report?.cash_conflict ? "los archivos difieren sobre el efectivo" : t.cash == null ? "no hay efectivo reportado" : !t.cash_complete && "el efectivo reportado está incompleto",
  ].filter(Boolean);

  return (
    <section className="card portfolio-summary" aria-label="Resumen">
      <div className="portfolio-total">
        <h2>{t.total_value != null ? "Valor total con efectivo" : "Valor de las posiciones"}</h2>
        <p className="portfolio-total-value">
          <Live value={total} scope={`${data.report?.as_of ?? "libro"}-${inMxn ? "MXN" : currency}`}>{fmtAmount(total, inMxn ? "MXN" : currency)}</Live> <span className="unit">{inMxn ? "MXN" : currency}</span>
        </p>
        {inMxn && <p className="portfolio-total-alt">{fmtMoney(t.total_value, currency)}</p>}
        {inMxn && fxAge > STALE_HOURS && <p className="small portfolio-fx-stale">El tipo de cambio tiene {fmtAge(fxAge)}.</p>}
        {t.total_value == null && <p className="muted small">No se suma un total: {missing.join(" y ") || "faltan datos"}.</p>}
      </div>
      <dl className="portfolio-result">
        <DayFigure day={t.day} currency={currency} />
        {results && <TotalGain results={results} currency={currency} />}
        <Figure
          label="Ganancia no realizada"
          value={`${fmtGain(t.unrealized_pnl, currency)}${t.unrealized_pnl != null ? ` ${currency}` : ""}`}
          sub={t.unrealized_pct != null ? `${fmtSigned(t.unrealized_pct, "%")} sobre el costo; solo lo que no has vendido` : null}
          tone={signClass(t.unrealized_pnl)}
        />
        <Invested money={results?.money} currency={currency} />
      </dl>
      <details className="portfolio-breakdown">
        <summary><h3>Detalle en {currency}</h3></summary>
        <dl>
          <Figure label="Posiciones" value={fmtAmount(t.market_value, currency)} />
          <Figure
            label="Efectivo"
            value={fmtAmount(t.cash, currency)}
            sub={data.report?.cash_conflict ? "Los archivos de la misma fecha difieren sobre el efectivo; revisa ambas fuentes." : t.cash_observed_at
              ? `${t.cash_complete ? "" : "Parcial. "}Reporte del ${fmtDate(t.cash_observed_at)}; no incluye movimientos posteriores.`
              : "Sin reporte de efectivo."}
          />
          <Figure label={data.report ? "Costo aproximado" : "Costo"} value={fmtAmount(t.cost_basis, currency)} />
          <Figure
            label="Ganancia realizada"
            value={fmtGain(realized, currency)}
            sub={t.realized_pnl == null && data.report ? (realized == null ? "El reporte no la incluye; consulta el libro contable." : "Según tu libro; el reporte no la incluye.") : null}
            tone={signClass(realized)}
          />
          {perf && (
            <Figure
              label="Rendimiento anual (XIRR)"
              value={perf.xirr_pct != null ? fmtSigned(perf.xirr_pct, "%") : "No evaluable"}
              sub={perf.reason?.replace(/^No evaluable:?\s*(.)/, (_, first) => first.toUpperCase())}
              tone={perf.xirr_pct != null ? signClass(perf.xirr_pct) : undefined}
            />
          )}
        </dl>
        {note && <p className="muted small">{note}</p>}
        {inMxn && <p className="muted small">{fx.pair} {fx.rate} ({providerLabel(fx.provider)}, {fmtDateTime(fx.observed_at)}). Es una referencia, no el tipo de cambio de tu broker.</p>}
      </details>
    </section>
  );
}

/** Lo que el libro registra de dinero que entra y sale; no es un saldo ni se suma al efectivo del reporte. */
function CashFlows({ flows, currency }) {
  if (!flows) return null;
  return (
    <section className="card cash-flows" aria-labelledby="cash-flows-title">
      <div>
        <h2 id="cash-flows-title">Dividendos y depósitos</h2>
        <p className="muted small">
          Registrados en el libro del {fmtDate(flows.from)} al {fmtDate(flows.to)}, en {currency}. Lo que no se haya anexado no aparece; no es tu saldo de efectivo.
        </p>
      </div>
      <dl>
        <Figure label="Dividendos netos" value={fmtAmount(flows.net_dividends, currency)} sub={`${fmtAmount(flows.dividends, currency)} cobrados`} />
        <Figure label="Retenciones" value={fmtAmount(flows.withholdings, currency)} />
        <Figure label="Depósitos" value={fmtAmount(flows.deposits, currency)} />
        {Number(flows.withdrawals) > 0 && <Figure label="Retiros" value={fmtAmount(flows.withdrawals, currency)} />}
      </dl>
      {flows.by_issuer.length > 0 && (
        <details className="report-changes">
          <summary>Dividendos netos por emisora ({flows.by_issuer.length})</summary>
          <ul>
            {flows.by_issuer.map((row) => (
              <li key={row.ticker}>
                <b>{row.ticker}</b>
                <span>{fmtAmount(row.net, currency)}</span>
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}

/** Silueta del resumen y la tabla: al llegar los datos nada salta de lugar. */
export function Loading() {
  return (
    <main className="wrap" aria-busy="true">
      <header className="top"><h1>Mi portafolio</h1></header>
      <p className="sr" role="status">Cargando…</p>
      <div className="skeleton" style={{ height: 44 }} />
      <div className="skeleton" style={{ height: 176 }} />
      <div className="skeleton" style={{ height: 480 }} />
    </main>
  );
}

/** Origen y antigüedad de lo que se ve: una línea discreta, que pasa a aviso si algo exige atención. */
function DataStatus({ data, requested }) {
  const { prices, report, unpriced_positions: unpriced } = data;
  const stale = prices.oldest_age_hours != null && prices.oldest_age_hours > STALE_HOURS;
  const attention = stale || unpriced > 0 || prices.uses_fallback || report?.cash_conflict;
  return (
    <p className={attention ? "notice warn" : "muted small"} role="status">
      {report
        ? <><b>Posiciones del reporte de GBM del {fmtDateTime(report.as_of)}</b>{" "}
          {prices.updated > 0
            ? `Precios posteriores en ${prices.updated} de ${data.positions.length} emisoras; el más antiguo tiene ${fmtAge(prices.oldest_age_hours)}.`
            : prices.oldest_age_hours != null && `Precios del reporte, de hace ${fmtAge(prices.oldest_age_hours)}.`}{" "}
          No incluye movimientos posteriores; el libro contable puede diferir.</>
        : <><b>Libro contable.</b>{" "}
          {requested === "report" && "No hay un reporte GBM único disponible para la otra vista. "}
          {prices.newest_at
            ? `Precios de ${prices.providers.map(providerLabel).join(", ")} (no son tiempo real): el más antiguo tiene ${fmtAge(prices.oldest_age_hours)} y el más reciente es del ${fmtDate(prices.newest_at)}.`
            : "No hay precios disponibles."}</>}
      {stale && <b> Precios desactualizados.</b>}
      {report?.cash_conflict && <b> Los archivos de la misma fecha difieren sobre el efectivo.</b>}
      {unpriced > 0 && ` ${unpriced} ${unpriced === 1 ? "posición" : "posiciones"} sin precio.`}
      {prices.uses_fallback &&
        " Incluye una fuente alterna no oficial (Yahoo Finance): puede retrasarse, cambiar o fallar sin aviso; verifica contra tu broker."}
    </p>
  );
}

function changeLabel(c) {
  if (c.kind === "ausente") return "ya no reportada";
  if (c.kind === "disminucion") return "disminuyó";
  return Number(c.previous) === 0 ? "nueva" : "aumentó";
}

/** Diferencias de cantidad contra el reporte anterior, plegadas para no empujar el resumen hacia abajo. */
function Omitted({ report }) {
  if (!report?.omitted?.length) return null;
  return <p className="notice warn" role="note">El total solo incluye acciones. Filas del reporte que quedaron fuera: {report.omitted.join("; ")}.</p>;
}

function ReportChanges({ report }) {
  if (!report?.previous_as_of) return null;
  const { changes } = report;
  const since = `al reporte del ${fmtDate(report.previous_as_of)}`;
  if (!changes.length) return <p className="muted small">Sin cambios de cantidad frente {since}.</p>;
  return (
    <details className="report-changes">
      <summary>{changes.length} {changes.length === 1 ? "cambio" : "cambios"} de cantidad frente {since}</summary>
      <ul>
        {changes.map((c) => (
          <li key={c.ticker}>
            <b>{c.ticker}</b>
            <span>{fmtQty(c.previous)} → {fmtQty(c.current)}</span>
            <span className="muted">{changeLabel(c)}</span>
          </li>
        ))}
      </ul>
      <p className="muted small">Una disminución no confirma una venta; el historial y la ganancia realizada requieren los movimientos.</p>
    </details>
  );
}

const ALLOC_TOP = 5;

/** Peso de cada emisora (el mismo `weight_pct` de la tabla) en una barra apilada; el resto se agrupa. */
function Allocation({ positions, currency }) {
  const weights = new Map();
  for (const p of positions) {
    if (p.weight_pct == null || Number(p.weight_pct) <= 0) continue;
    weights.set(p.ticker, (weights.get(p.ticker) ?? 0) + Number(p.weight_pct));
  }
  const rows = [...weights].map(([ticker, pct]) => ({ ticker, pct })).sort((a, b) => b.pct - a.pct);
  if (rows.length < 2) return null;
  const parts = rows.slice(0, ALLOC_TOP).map((r, i) => ({ ...r, color: `var(--cat-${i + 1})` }));
  const others = rows.slice(ALLOC_TOP);
  const rest = others.reduce((s, r) => s + r.pct, 0);
  if (rest > 0) parts.push({ ticker: `Otras ${others.length}`, pct: rest, color: "var(--cat-rest)" });
  const summary = parts.map((r) => `${r.ticker} ${r.pct.toFixed(1)}%`).join(", ");
  return (
    <section className="card alloc" aria-labelledby="alloc-title">
      <div>
        <h2 id="alloc-title">Dónde está tu dinero</h2>
        <p className="muted small">Peso sobre las posiciones con precio en {currency}, sin efectivo. No es una recomendación.</p>
      </div>
      <div className="alloc-bar" role="img" aria-label={`Distribución: ${summary}`}>
        {parts.map((r) => (
          <span key={r.ticker} style={{ flexGrow: r.pct, background: r.color }} />
        ))}
      </div>
      <ul className="alloc-legend" aria-hidden="true">
        {parts.map((r) => (
          <li key={r.ticker}>
            <i style={{ background: r.color }} />
            <b>{r.ticker}</b>
            <span>{r.pct.toFixed(1)}%</span>
          </li>
        ))}
      </ul>
    </section>
  );
}

export default function Dashboard() {
  const router = useRouter();
  const [state, setState] = useState({ status: "loading" });
  const asked = useSearchParams().get("ver");
  const view = VIEWS.some(([key]) => key === asked) ? asked : VIEWS[0][0];
  const setView = (key) => window.history.replaceState(null, "", key === VIEWS[0][0] ? "/" : `/?ver=${key}`);
  const [currency, setCurrency] = useState("");
  const [source, setSource] = useState("report");
  const [notice, setNotice] = useState("");
  const [switching, setSwitching] = useState(false);
  const results = useStockResults(state.data);
  const attention = useAttention(state.data);

  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const data = await api("/api/v1/portfolio/dashboard?source=report");
        if (alive) setState({ status: "ready", data });
      } catch (err) {
        if (!alive) return;
        if (err instanceof ApiError && (err.status === 401 || err.status === 403)) {
          router.replace("/login");
        } else {
          setState({ status: "error", message: err.message });
        }
      }
    })();
    return () => {
      alive = false;
    };
  }, [router]);

  // El tipo de cambio y los precios se piden al abrir y cada pocos minutos con la pestaña visible; si falla queda el anterior,
  // con su fecha a la vista.
  const ready = state.status === "ready";
  useEffect(() => {
    if (!ready) return;
    let alive = true;
    const refresh = async () => {
      if (document.visibilityState !== "visible") return;
      try {
        const [fx, prices] = await Promise.all([
          api("/api/v1/market/fx/refresh", { method: "POST" }),
          api("/api/v1/market/prices/refresh", { method: "POST" }),
        ]);
        if (!(fx.updated || prices.updated) || !alive) return;
        const data = await api(`/api/v1/portfolio/dashboard${source === "report" ? "?source=report" : ""}`);
        if (alive) setState({ status: "ready", data });
      } catch {
        // sin conexión o sesión vencida: la pantalla conserva lo que ya mostraba
      }
    };
    // Los cierres diarios se descargan en segundo plano, solo si falta la última sesión. Van después de los precios: comparten
    // el límite de consultas por minuto.
    refresh().then(() => api("/api/v1/technical/portfolio-history-refresh", { method: "POST", body: { auto: true } })).catch(() => {});
    const timer = setInterval(refresh, MARKET_REFRESH_MS);
    return () => {
      alive = false;
      clearInterval(timer);
    };
  }, [ready, source]);

  if (state.status === "loading") return <Loading />;
  if (state.status === "error")
    return (
      <main className="wrap">
        <p role="alert" className="error">No se pudo cargar el dashboard: {state.message}</p>
      </main>
    );

  const { data } = state;
  const currencies = Object.keys(data.totals_by_currency);
  const cur = currencies.includes(currency) ? currency : currencies[0];
  const t = cur ? data.totals_by_currency[cur] : null;
  const positions = data.positions.filter((p) => p.currency === cur);

  // Un fallo al refrescar no tira la pantalla: se avisa y se conserva lo que ya se veía.
  async function reloadDashboard() {
    const refreshed = await api(`/api/v1/portfolio/dashboard${source === "report" ? "?source=report" : ""}`);
    setState({ status: "ready", data: refreshed });
    setNotice("");
  }

  async function changeSource(next) {
    if (next === source || switching) return;
    setSwitching(true);
    try {
      const refreshed = await api(`/api/v1/portfolio/dashboard${next === "report" ? "?source=report" : ""}`);
      setSource(next);
      setState({ status: "ready", data: refreshed });
      setNotice("");
    } catch (err) {
      if (err instanceof ApiError && (err.status === 401 || err.status === 403)) router.replace("/login");
      else setNotice(`No se pudo cambiar la fuente de posiciones: ${err.message}. Intenta de nuevo.`);
    } finally {
      setSwitching(false);
    }
  }

  return (
    <main className="wrap">
      <header className="top">
        <h1>Mi portafolio</h1>
        {view === "posiciones" && (
          <div className="segmented" role="group" aria-label="Fuente de posiciones">
            <button type="button" onClick={() => changeSource("report")} aria-pressed={source === "report"}>Último reporte GBM</button>
            <button type="button" onClick={() => changeSource("ledger")} aria-pressed={source === "ledger"}>Libro contable</button>
          </div>
        )}
      </header>

      <nav className="portfolio-tabs" aria-label="Secciones del portafolio">
        {VIEWS.map(([key, label]) => <button key={key} type="button" aria-pressed={view === key} onClick={() => setView(key)}>{label}</button>)}
        <Link href="/informe">Informe en PDF</Link>
      </nav>

      {notice && <p role="alert" className="notice warn">{notice}</p>}
      <BackupNotice />

      {view === "gbm" ? <GbmImport onImported={reloadDashboard} /> : (
        <MotionPanel key={view} className="portfolio-overview" aria-busy={switching}>
          {!t ? (
            <div className="card empty">
              <h2>Aún no hay posiciones</h2>
              <p>Carga tu reporte XLSX de GBM y tus PDF de compras y ventas para ver tu portafolio aquí.</p>
              <button type="button" onClick={() => setView("gbm")}><Icon name="upload" /> Importar de GBM</button>
            </div>
          ) : (
            <>
              {currencies.length > 1 && <label className="portfolio-currency">Moneda del resumen
                <select value={cur} onChange={(e) => setCurrency(e.target.value)}>{currencies.map((c) => <option key={c}>{c}</option>)}</select>
              </label>}
              {view === "posiciones" && <>
                <Summary data={data} currency={cur} results={results.data?.[cur]} />
                <div className="portfolio-status">
                  <DataStatus data={data} requested={source} />
                  {attention.items.length > 0 && <a className="small" href="#attention-title">{plural(attention.items.length, "aviso", "avisos")} por revisar</a>}
                </div>
                <Omitted report={data.report} />
                {positions.length > 0 && <PositionsTable positions={positions} currency={cur} origin={data.report?.as_of ?? "libro"} version={data} />}
                <ReportChanges report={data.report} />
                <Attention attention={attention} />
                <Allocation positions={positions} currency={cur} />
                <PriceRange currency={cur} version={data} />
                <Watchlist version={data} />
              </>}
              {view === "rendimiento" && <>
                {results.data && !results.data[cur] && <p className="notice">Tu libro aún no tiene movimientos en {cur} para calcular tu ganancia.</p>}
                <StockResults currency={cur} results={results} />
                <ValueHistory currency={cur} />
                <YearByYear currency={cur} />
              </>}
              {view === "dividendos" && <>
                {!data.cash_flows?.[cur] && <p className="notice">Tu libro aún no tiene dividendos ni depósitos en {cur}.</p>}
                <CashFlows flows={data.cash_flows?.[cur]} currency={cur} />
                <DividendIncome currency={cur} />
              </>}
            </>
          )}
        </MotionPanel>
      )}
      {view === "posiciones" && <p className="muted small">{data.disclaimer}</p>}
    </main>
  );
}
