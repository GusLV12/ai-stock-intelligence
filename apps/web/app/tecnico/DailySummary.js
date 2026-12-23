import { fmtDay, fmtQuote, providerLabel, signClass } from "../lib/api";

const LEVEL = { support: "soporte", resistance: "resistencia" };
const plain = (v) => (v == null ? "—" : Number(v).toLocaleString("es-MX", { maximumFractionDigits: 4 }));

/** Valores de una condición: número, pareja de números o lista de niveles [tipo, precio, toques]. */
function fmtCondition(value) {
  if (!Array.isArray(value)) return typeof value === "number" ? plain(value) : String(value ?? "—");
  if (!value.length) return "ninguno";
  return value
    .map((v) => (Array.isArray(v) ? `${LEVEL[v[0]] ?? v[0]} ${plain(v[1])} (${v[2]} ${v[2] === 1 ? "toque" : "toques"})` : plain(v)))
    .join(Array.isArray(value[0]) ? ", " : " / ");
}

/** Lo que se consulta primero: precio, variación y los dos indicadores de contexto, sobre el gráfico. */
export function ChartHead({ ticker, currency, data }) {
  const { context, freshness: f } = data;
  // Siempre contra la sesión anterior, aunque el gráfico esté en velas semanales o mensuales.
  const previous = data.previous_close != null ? Number(data.previous_close) : null;
  const change = previous ? (Number(context.last_close) / previous - 1) * 100 : null;
  return (
    <div className="chart-head">
      <div>
        <h2>{ticker}</h2>
        <p className="chart-price">
          {fmtQuote(context.last_close, currency)} <span>{currency}</span>
          {change != null && <strong className={signClass(change)}>{change > 0 ? "+" : change < 0 ? "−" : ""}{Math.abs(change).toFixed(2)}%</strong>}
        </p>
        <p className="muted small">Cierre del {fmtDay(f.last_bar)}, {f.age_days === 0 ? "hoy" : `hace ${f.age_days} ${f.age_days === 1 ? "día" : "días"}`} · {providerLabel(f.provider)}</p>
      </div>
      <dl>
        <div><dt>RSI 14</dt><dd>{context.rsi == null ? "—" : Number(context.rsi).toFixed(1)}</dd></div>
        <div><dt>ATR 14</dt><dd>{context.atr == null ? "—" : fmtQuote(context.atr, currency)}</dd></div>
      </dl>
    </div>
  );
}

const STATE = { true: ["Activa", "is-on"], false: ["No activa", ""], null: ["No evaluable", "is-off"] };
const ORDER = { true: 0, false: 1, null: 2 };

/** Señales en una lista densa: primero las activas y al final las que no se pueden evaluar, con su motivo. */
export function Signals({ signals }) {
  const evaluable = signals.filter((s) => s.fired !== null);
  const active = evaluable.filter((s) => s.fired).length;
  const sorted = [...signals].sort((a, b) => ORDER[a.fired] - ORDER[b.fired]);
  return (
    <section className="signals" aria-labelledby="signals-title">
      <div className="data-table-head">
        <h2 id="signals-title">Señales</h2>
        <p className="muted small">{active} de {evaluable.length} evaluables {active === 1 ? "activa" : "activas"} · eventos reproducibles, no recomendaciones</p>
      </div>
      <ul>
        {sorted.map((s) => {
          const [label, tone] = STATE[s.fired];
          return (
            <li key={s.id}>
              <div><h3>{s.name}</h3><p>{s.rule}</p></div>
              <div className="signal-values">
                {s.reason ? <p>{s.reason}</p> : s.conditions.map((c) => <p key={c.text}><span>{c.text}:</span> {fmtCondition(c.value)}</p>)}
              </div>
              <span className={`badge ${tone}`}>{label}</span>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
