"use client";

import Icon from "../lib/Icon";

// Casos guardados mientras la pantalla está abierta, lado a lado y exportables con sus supuestos.
const FIELDS = {
  initial: ["Valor inicial"], final: ["Valor final"], years: ["Años"],
  buy_price: ["Precio de compra"], fundamental_initial: ["Fundamental por acción"], growth: ["Crecimiento anual", true],
  exit_multiple: ["Múltiplo de salida"], dilution: ["Dilución anual", true], dividends_per_share: ["Dividendos por acción"],
  future_value: ["Valor futuro"], target_return: ["Rentabilidad objetivo", true],
  estimated_value: ["Valor estimado"], margin_of_safety: ["Margen de seguridad", true],
};
const RESULTS = [
  ["cagr", "CAGR", true], ["total_return", "Retorno total", true], ["cagr_price", "CAGR del precio", true],
  ["price_future", "Precio futuro"], ["total_irr", "TIR total", true],
  ["max_price_by_return", "Precio máximo por rentabilidad"], ["max_price_by_margin_of_safety", "Precio máximo por margen"],
  ["conservative_max_price", "Precio conservador"],
];
const SCENARIOS = { base: "base", bear: "pesimista", bull: "optimista" };

const percent = (v) => String(Number((Number(v) * 100).toFixed(4)));
const assumption = (key, value) => (Array.isArray(value) ? value.join("; ") : FIELDS[key][1] ? percent(value) : String(value));

/* Una fila por caso; una proyección con escenarios da una fila por escenario, cada una con sus supuestos. */
export function toRows({ name, label, body, result }) {
  const row = (title, inputs, out) => ({
    name: title, label,
    assumptions: Object.keys(FIELDS).filter((k) => inputs[k] != null).map((k) => [k, assumption(k, inputs[k])]),
    results: RESULTS.filter(([k]) => out[k] != null).map(([k, , isPct]) => [k, isPct ? percent(out[k]) : Number(out[k]).toFixed(2)]),
  });
  if (!result.scenarios) return [row(name, body, result)];
  return Object.entries(result.scenarios).map(([key, out]) => row(`${name} · ${SCENARIOS[key] ?? key}`, { ...body, ...body.scenarios?.[key] }, out));
}

const title = (key) => {
  const [text, isPct] = FIELDS[key] ?? RESULTS.filter(([k]) => k === key).map(([, t, p]) => [t, p])[0];
  return isPct ? `${text} (%)` : text;
};

// Una celda que empiece como fórmula se escribe como texto.
const cell = (value) => {
  let text = String(value ?? "");
  if (/^[=+\-@\t\r]/.test(text) && Number.isNaN(Number(text))) text = `'${text}`;
  return `"${text.replaceAll('"', '""')}"`;
};

export function toCsv(rows) {
  const used = (order, part) => order.filter((k) => rows.some((r) => r[part].some(([key]) => key === k)));
  const inputs = used(Object.keys(FIELDS), "assumptions");
  const outputs = used(RESULTS.map(([k]) => k), "results");
  const lines = [["Caso", "Calculadora", ...inputs.map(title), ...outputs.map(title)]];
  for (const r of rows) {
    const values = Object.fromEntries([...r.assumptions, ...r.results]);
    lines.push([r.name, r.label, ...[...inputs, ...outputs].map((k) => values[k] ?? "")]);
  }
  return `\ufeff${lines.map((line) => line.map(cell).join(",")).join("\r\n")}\r\n`;
}

export default function Comparar({ cases, onRemove, onClear }) {
  if (!cases.length) return null;
  const rows = cases.flatMap((c) => toRows(c).map((r) => ({ ...r, id: c.id })));
  const text = (pairs) => pairs.map(([k, v]) => `${title(k)}: ${v}`).join(" · ");

  function download() {
    const url = URL.createObjectURL(new Blob([toCsv(rows)], { type: "text/csv;charset=utf-8" }));
    const link = document.createElement("a");
    link.href = url; link.download = "comparacion-escenarios.csv"; link.click();
    URL.revokeObjectURL(url);
  }

  return (
    <section className="stack" aria-label="Comparación de casos">
      <h2>Comparación</h2>
      <p className="muted small">Cada caso depende de sus supuestos; no es un pronóstico. La lista se pierde al salir de la pantalla: expórtala si quieres conservarla.</p>
      <div className="tablewrap"><table><caption className="sr">Casos comparados</caption>
        <thead><tr><th>Caso</th><th>Calculadora</th><th>Supuestos</th><th>Resultado</th><th>Quitar</th></tr></thead>
        <tbody>{rows.map((r) => <tr key={r.name}><th scope="row">{r.name}</th><td>{r.label}</td><td>{text(r.assumptions)}</td><td>{text(r.results)}</td>
          <td><button type="button" className="ghost" onClick={() => onRemove(r.id)} aria-label={`Quitar ${r.name}`}>Quitar</button></td></tr>)}</tbody>
      </table></div>
      <div className="row-actions">
        <button type="button" onClick={download}><Icon name="download" /> Exportar comparación (CSV)</button>
        <button type="button" className="ghost" onClick={onClear}>Vaciar</button>
      </div>
    </section>
  );
}
