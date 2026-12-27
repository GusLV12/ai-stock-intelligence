"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { api, ApiError, fmtAge, fmtAmount, fmtDateTime, fmtDay, fmtMoney, fmtNumber, fmtQty, numText, plural, providerLabel } from "../lib/api";
import ConfirmDialog from "../lib/ConfirmDialog";
import Loading from "../lib/Loading";

const PATH = "/api/v1/portfolio/goal";
const NAMES = { low: "Bajo", mid: "Medio", high: "Alto" };
const monthFmt = new Intl.DateTimeFormat("es-MX", { month: "long", year: "numeric", timeZone: "UTC" });
const month = (iso) => monthFmt.format(new Date(`${iso}T00:00:00Z`));
const percent = (v) => `${fmtQty(v)}%`;

function duration(months) {
  const years = Math.floor(months / 12), rest = months % 12;
  return [years && plural(years, "año", "años"), rest && plural(rest, "mes", "meses")].filter(Boolean).join(" y ");
}

function Field({ label, name, hint, value, ...rest }) {
  return (
    <label className="field">
      <span>{label}</span>
      <input name={name} defaultValue={value} autoComplete="off" inputMode="decimal" {...rest} />
      {hint && <small className="muted">{hint}</small>}
    </label>
  );
}

function GoalForm({ goal, busy, onSave, onRemove }) {
  const shown = (key, initial = "") => (goal ? (goal[key] == null ? "" : fmtQty(goal[key])) : initial);
  function submit(e) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    const body = { currency: f.get("currency"), target_month: f.get("target_month") };
    for (const key of ["amount", "monthly", "low_pct", "mid_pct", "high_pct", "inflation_pct"]) body[key] = numText(f.get(key)) ?? null;
    onSave(body);
  }
  return (
    <form className="card form" onSubmit={submit}>
      <fieldset>
        <legend>Tu meta</legend>
        <Field label="Cuánto quieres juntar" name="amount" value={shown("amount")} placeholder="1,000,000" required />
        <label className="field"><span>Moneda</span>
          <select name="currency" defaultValue={goal?.currency ?? "MXN"}><option value="MXN">Pesos (MXN)</option><option value="USD">Dólares (USD)</option></select>
        </label>
        <Field label="Para cuándo" name="target_month" type="month" inputMode={undefined} value={goal?.target_month.slice(0, 7)} placeholder="AAAA-MM" required />
        <Field label="Cuánto aportas al mes" name="monthly" value={shown("monthly")} hint="En la misma moneda. Pon 0 si no vas a aportar." placeholder="3,000" required />
      </fieldset>
      <fieldset>
        <legend>Rendimiento anual que quieres suponer</legend>
        <Field label="Bajo (%)" name="low_pct" value={shown("low_pct", "0")} hint="Puede ser negativo" inputMode="text" required />
        <Field label="Medio (%)" name="mid_pct" value={shown("mid_pct", "5")} inputMode="text" required />
        <Field label="Alto (%)" name="high_pct" value={shown("high_pct", "10")} inputMode="text" required />
        <Field label="Inflación anual (%)" name="inflation_pct" value={shown("inflation_pct")} hint="Opcional: muestra cuánto sería en dinero de hoy" />
      </fieldset>
      {!goal && <p className="muted small">Los porcentajes iniciales solo son un punto de partida, no lo que se espera que ganes. Cámbialos si quieres probar otros.</p>}
      <div className="row-actions">
        <button type="submit" disabled={busy}>{busy ? "Calculando…" : goal ? "Guardar cambios" : "Guardar y ver escenarios"}</button>
        {goal && <button type="button" className="ghost" disabled={busy} onClick={onRemove}>Quitar meta</button>}
      </div>
    </form>
  );
}

/** 0.407 → "41 de cada 100": con sorteos no tiene sentido dar decimales. */
function outOf100(value) {
  const n = Number(value) * 100;
  return n > 0 && n < 1 ? "menos de 1 de cada 100" : n > 99 && n < 100 ? "más de 99 de cada 100" : `${Math.round(n)} de cada 100`;
}

const whole = (v) => Number(v).toLocaleString("es-MX", { maximumFractionDigits: 0 });

/** El mismo supuesto, pero con subidas y bajadas como las del historial de la cartera de hoy. */
function Swings({ data, goal }) {
  if (!data.scenarios) return <p className="muted small">No se puede ver con altibajos: {data.reason}</p>;
  return (
    <section className="card stack" aria-labelledby="goal-swings">
      <h2 id="goal-swings">¿Y si no crece parejo?</h2>
      <p className="muted">El mismo rendimiento, con altibajos como los que tuvo tu cartera de hoy entre el {fmtDay(data.from)} y el {fmtDay(data.to)}.</p>
      <div className="tablewrap"><table className="goal-swings">
        <caption className="sr">Meta con altibajos, en {goal.currency}</caption>
        <thead><tr><th scope="col">Escenario</th><th scope="col" className="num">8 de cada 10 caminos, en {goal.currency}</th><th scope="col" className="num">Llegan a la meta</th></tr></thead>
        <tbody>{Object.entries(data.scenarios).map(([name, s]) => (
          <tr key={name}><th scope="row">{NAMES[name]}<small className="src">{percent(goal[`${name}_pct`])} al año</small></th>
            <td className="num"><span className="nowrap">{whole(s.low)}</span> a <span className="nowrap">{whole(s.high)}</span></td><td className="num">{outOf100(s.reach_share)}</td></tr>
        ))}</tbody>
      </table></div>
      <p className="muted small">Son {whole(data.paths)} caminos armados con meses reales en distinto orden; cuentan los que tienen la meta al llegar la fecha. No es la probabilidad real de lograrla: depende del rendimiento que supusiste y de que el futuro se parezca al pasado{goal.currency === "MXN" && ". Tampoco incluye los cambios del dólar"}.</p>
    </section>
  );
}

function Scenario({ row, goal, today }) {
  const { currency } = goal;
  const extra = Number(row.monthly_needed) - Number(goal.monthly);
  return (
    <article className="card goal-scenario" aria-label={`Escenario ${NAMES[row.name].toLowerCase()}`}>
      <h3>{NAMES[row.name]} <span className="muted">{percent(row.annual_pct)} al año</span></h3>
      <p className="goal-final">{fmtAmount(row.final, currency)}</p>
      <p><span className={row.reaches ? "badge" : "badge is-off"}>{row.reaches ? "Llega a la meta" : "No llega a tiempo"}</span></p>
      <dl>
        <div><dt>{row.reaches ? "Te sobrarían" : "Te faltarían"}</dt><dd>{fmtAmount(Math.abs(Number(row.difference)), currency)}</dd></div>
        <div><dt>{Number(row.growth) < 0 ? "Perderías" : "Vendría de rendimiento"}</dt><dd>{fmtAmount(Math.abs(Number(row.growth)), currency)}</dd></div>
        <div><dt>Llegarías en</dt><dd>{row.reached_month == null ? "Más de 50 años" : row.reached_month <= today ? "Ya la tienes" : month(row.reached_month)}</dd></div>
        <div><dt>Aportación para llegar a tiempo</dt><dd>{fmtAmount(row.monthly_needed, currency)} al mes
          {extra >= 0.005 && <small className="src">{fmtAmount(extra, currency)} más que ahora</small>}</dd></div>
        {row.final_today != null && <div><dt>En dinero de hoy</dt><dd>{fmtAmount(row.final_today, currency)}</dd></div>}
      </dl>
    </article>
  );
}

function Path({ path, scenarios, currency }) {
  return (
    <details className="report-changes">
      <summary>Ver año por año</summary>
      <div className="tablewrap" tabIndex={0} role="region" aria-label="Avance por año, con desplazamiento">
        <table>
          <caption className="sr">Saldo supuesto por año, en {currency}</caption>
          <thead><tr><th scope="col">Fecha</th><th scope="col" className="num">Lo de hoy más lo que aportes</th>{scenarios.map((s) => <th key={s.name} scope="col" className="num">{NAMES[s.name]}</th>)}</tr></thead>
          <tbody>{path.map((p) => <tr key={p.month}><th scope="row">{month(p.month)}</th><td className="num">{fmtAmount(p.paid, currency)}</td>
            {scenarios.map((s) => <td key={s.name} className="num">{fmtAmount(p.values[s.name], currency)}</td>)}</tr>)}</tbody>
        </table>
      </div>
    </details>
  );
}

function needed(rate) {
  if (rate == null) return "Con esta aportación y esta fecha no llegarías ni con un rendimiento de 100% cada año. Aporta más o elige una fecha posterior.";
  if (Number(rate) === 0) return "Con lo que tienes y lo que aportes llegarías aunque tus inversiones no rindieran nada, siempre que no pierdan valor.";
  return `Con esta aportación necesitarías ganar cerca de ${fmtNumber(rate)}% cada año para llegar a tiempo. Nadie puede asegurarte un rendimiento.`;
}

function Result({ data }) {
  const { goal, projection: p, start } = data;
  const { currency } = goal;
  const done = Number(p.progress_pct);
  return (
    <section className="stack" aria-label="Escenarios de tu meta">
      <div className="card goal-progress">
        <h2>Llevas {fmtNumber(Math.floor(done * 100) / 100)}% de tu meta</h2>
        <progress max="100" value={done} aria-label="Avance hacia la meta" />
        <p>Tienes {fmtMoney(start.value, currency)} de {fmtMoney(goal.amount, currency)}. Quedan {duration(p.months)}, hasta {month(goal.target_month)}, y aportarías {fmtMoney(p.contributed, currency)} más.</p>
        <p>{needed(p.rate_needed_pct)}</p>
        {p.target_today != null && <p>Con una inflación de {percent(goal.inflation_pct)} al año, tu meta compraría lo que hoy compran {fmtMoney(p.target_today, currency)}.</p>}
        <p className="muted small">Lo que tienes son tus posiciones más el efectivo reportado{start.price_age_hours != null && `; el precio más antiguo tiene ${fmtAge(start.price_age_hours)}`}.
          {start.fx && ` Convertido a ${fmtNumber(start.fx.rate)} pesos por dólar (${providerLabel(start.fx.provider)}, ${fmtDateTime(start.fx.observed_at)}); si el dólar cambia, tu avance también.`}
          {start.warnings.map((w) => ` ${w}`)}</p>
      </div>
      <p className="notice warn" role="note">{data.note}</p>
      <h2>Cuánto tendrías en {month(goal.target_month)}, en {currency}</h2>
      <div className="goal-scenarios">{p.scenarios.map((row) => <Scenario key={row.name} row={row} goal={goal} today={data.today} />)}</div>
      {data.swings && <Swings data={data.swings} goal={goal} />}
      <Path path={p.path} scenarios={p.scenarios} currency={currency} />
    </section>
  );
}

/** Meta de inversión: cuánto, para cuándo y con qué aportación. Los escenarios parten del valor de hoy y los calcula el servidor. */
export default function Meta() {
  const router = useRouter();
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [asking, setAsking] = useState(false);

  function fail(e) {
    if (e instanceof ApiError && (e.status === 401 || e.status === 403)) router.replace("/login");
    else setError(e.message);
  }

  useEffect(() => {
    let alive = true;
    api(PATH).then((d) => { if (alive) setData(d); }).catch((e) => { if (alive) fail(e); });
    return () => { alive = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function save(body) {
    setBusy(true); setError("");
    try { setData(await api(PATH, { method: "PUT", body })); }
    catch (e) { fail(e); }
    finally { setBusy(false); }
  }

  async function remove() {
    await api(PATH, { method: "DELETE" });
    setData({ goal: null, projection: null });
  }

  return (
    <main className="wrap">
      <header className="top"><div>
        <h1>Meta de inversión</h1>
        <p className="muted">Pon cuánto quieres juntar, para cuándo y cuánto aportas al mes. Verás hasta dónde llegarías desde lo que tienes hoy.</p>
      </div></header>
      {!data && !error && <Loading label="Cargando tu meta…" rows={[260, 180]} />}
      {data && <GoalForm key={data.goal?.updated_at ?? "nueva"} goal={data.goal} busy={busy} onSave={save} onRemove={() => setAsking(true)} />}
      {error && <p role="alert" className="notice warn">{error}</p>}
      {data?.reason && <p role="status" className="notice warn">{data.reason}</p>}
      {data?.projection && <Result data={data} />}
      {asking && <ConfirmDialog title="¿Quitar tu meta?" confirmLabel="Quitar" onConfirm={remove} onClose={() => setAsking(false)}>
        <p>Se borran el monto, la fecha y tus supuestos. Tus inversiones y movimientos no cambian.</p>
      </ConfirmDialog>}
    </main>
  );
}
