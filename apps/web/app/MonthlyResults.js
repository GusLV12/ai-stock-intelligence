import { fmtDay, fmtGain, fmtSigned, plural, signClass } from "./lib/api";
import Value from "./lib/Value";

const long = new Intl.DateTimeFormat("es-MX", { month: "long", year: "numeric", timeZone: "UTC" });
const short = new Intl.DateTimeFormat("es-MX", { month: "short", timeZone: "UTC" });
const at = (month) => new Date(`${month}-01T00:00:00Z`);
const percent = (v) => fmtSigned(v, "%");

/** Resultado y rendimiento de cada mes, del más reciente al primero, con el S&P 500 al lado si hay cierres. */
export default function MonthlyResults({ data, from, to, currency, ticker }) {
  const { years, count, positive, compared, beat_index: beat, best, worst } = data;
  const money = (m) => `${percent(m.twr_pct)}, ${fmtGain(m.gain, currency)}`;
  const cells = (r) => <>
    <td className={`num ${signClass(r.gain)}`}><Value>{fmtGain(r.gain, currency)}</Value></td>
    <td className="num"><span className={signClass(r.twr_pct)}>{percent(r.twr_pct)}</span>{ticker && <small className="src col-narrow">{ticker} {percent(r.index_pct)}</small>}</td>
    {ticker && <td className="num col-wide">{percent(r.index_pct)}</td>}
  </>;
  return <div className="monthly">
    <h3>Mes por mes</h3>
    {count > 0 && <p>
      Ganaste en {positive} de {plural(count, "mes", "meses")}{compared > 0 && ` y le ganaste al S&P 500 en ${beat} de ${compared}`}.
      {count > 1 && <> El mejor fue {long.format(at(best.month))} ({money(best)}) y el peor, {long.format(at(worst.month))} ({money(worst)}).</>}
    </p>}
    <details>
      <summary>Ver cada mes</summary>
      <div className="data-table"><div className="tablewrap"><table>
        <caption className="sr">Resultado por año y por mes</caption>
        <thead><tr><th scope="col">Periodo</th><th scope="col" className="num">Resultado</th><th scope="col" className="num">Tus acciones</th>{ticker && <th scope="col" className="num col-wide">{ticker}</th>}</tr></thead>
        {[...years].reverse().map((y) => <tbody key={y.year}>
          <tr><th scope="row">{y.year}</th>{cells(y)}</tr>
          {[...y.months].reverse().map((m) => <tr key={m.month}><th scope="row">{short.format(at(m.month))}</th>{cells(m)}</tr>)}
        </tbody>)}
      </table></div></div>
    </details>
    <p className="muted small">
      Resultado en {currency}, con dividendos netos y comisiones. Los porcentajes no cuentan tus aportaciones como ganancia (TWR); por eso un mes puede tener buen porcentaje y poco dinero.
      {` El primer y el último mes no están completos: el periodo va del ${fmtDay(from)} al ${fmtDay(to)}.`}
    </p>
  </div>;
}
