"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { api, ApiError, apiUpload, fmtAmount, plural } from "../lib/api";
import { KeepSigns } from "../lib/Value";

const PATH = "/api/v1/imports/statement-cash";
const monthFmt = new Intl.DateTimeFormat("es-MX", { month: "long", year: "numeric", timeZone: "UTC" });
const monthName = new Intl.DateTimeFormat("es-MX", { month: "long", timeZone: "UTC" });
const month = (iso) => monthFmt.format(new Date(`${iso}T00:00:00Z`));
const signed = (v, currency) => `${Number(v) > 0 ? "+" : ""}${fmtAmount(v, currency)}`;

function badge(row) {
  if (row.status === "ok") return ["Cuadra", "badge"];
  if (row.status === "not_evaluable") return ["No evaluable", "badge is-off"];
  if (row.pending?.explains && row.pending.awaits) return [`Espera ${monthName.format(new Date(`${row.pending.awaits}T00:00:00Z`))}`, "badge is-off"];
  return row.pending?.explains ? ["Falta cargar", "badge is-off"] : ["No cuadra", "badge is-fail"];
}

function Detail({ row, currency }) {
  const wait = row.pending;
  return <>
    {row.reason && <small className="src">{row.reason}</small>}
    {row.parts.map((p) => <small key={p.name} className="src">{p.name}: el estado dice <KeepSigns>{fmtAmount(p.statement, currency)}</KeepSigns> y tu libro <KeepSigns>{fmtAmount(p.book, currency)}</KeepSigns>.</small>)}
    {wait?.explains && wait.awaits && <small className="src">Este estado ya está cargado. Tu libro tiene de {wait.tickers.join(" y ")} una cifra estimada que junta compras de este mes con otras posteriores. Las {wait.count} operaciones de este mes (<KeepSigns>{fmtAmount(wait.amount, currency)}</KeepSigns>, justo la diferencia) entrarán cuando subas el estado de {month(wait.awaits)}.</small>}
    {wait && !(wait.explains && wait.awaits) && <small className="src">{plural(wait.count, "operación de tus PDF sigue", "operaciones de tus PDF siguen")} sin cargar ({wait.tickers.join(", ")}): <KeepSigns>{fmtAmount(wait.amount, currency)}</KeepSigns>{wait.explains ? ". Explican la diferencia." : "."}</small>}
    {row.estimated > 0 && <small className="src">Incluye {plural(row.estimated, "movimiento estimado", "movimientos estimados")}.</small>}
  </>;
}

/** Compara el efectivo de cada estado de cuenta con el que resulta del libro. No modifica movimientos. */
export default function EfectivoEstados() {
  const router = useRouter();
  const input = useRef(null);
  const [accounts, setAccounts] = useState(null);
  const [account, setAccount] = useState("");
  const [loaded, setLoaded] = useState(null);
  const [files, setFiles] = useState([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  function fail(e) {
    if (e instanceof ApiError && (e.status === 401 || e.status === 403)) router.replace("/login");
    else setError(e.message);
  }

  useEffect(() => {
    let alive = true;
    api("/api/v1/accounts").then((data) => {
      if (!alive) return;
      const list = (Array.isArray(data) ? data : data.results ?? []).filter((a) => a.broker === "GBM_USA");
      setAccounts(list);
      if (list.length === 1) setAccount(String(list[0].id));
    }).catch((e) => { if (alive) fail(e); });
    return () => { alive = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (!account) return undefined;
    let alive = true;
    api(`${PATH}?account=${account}`).then((data) => { if (alive) setLoaded({ account, data }); }).catch((e) => { if (alive) fail(e); });
    return () => { alive = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [account]);

  async function upload(e) {
    e.preventDefault();
    setBusy(true); setError("");
    try {
      setLoaded({ account, data: await apiUpload(PATH, files, { account }) });
      setFiles([]);
      if (input.current) input.current.value = "";
    } catch (err) { fail(err); }
    finally { setBusy(false); }
  }

  const data = loaded?.account === account ? loaded.data : null;
  const docs = data?.documents ?? [];
  const rejected = docs.filter((d) => d.result === "error");
  const count = (result) => docs.filter((d) => d.result === result).length;
  const waiting = data ? data.rows.filter((r) => r.status === "difference" && r.pending?.explains).length : 0;
  const wrong = data ? data.summary.difference - waiting : 0;

  return (
    <main className="wrap">
      <header className="top"><div>
        <h1>Cuadre de efectivo</h1>
        <p className="muted">Comprueba, mes por mes, que el efectivo de tu libro sea el mismo que declara tu estado de cuenta. Si no lo es, falta o sobra algún movimiento. No modifica tus movimientos: solo guarda el resumen de cada estado.</p>
      </div></header>
      <form className="sales-filters" onSubmit={upload}>
        <label>Cuenta GBM <select value={account} disabled={busy} onChange={(e) => { setAccount(e.target.value); setError(""); }} required>
          <option value="">Selecciona una cuenta</option>
          {(accounts ?? []).map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
        </select></label>
        <label>Estados de cuenta (PDF) <input ref={input} type="file" accept="application/pdf,.pdf" multiple required disabled={busy}
          onChange={(e) => setFiles(Array.from(e.target.files ?? []))} /></label>
        <button type="submit" disabled={busy || !account || !files.length}>{busy ? "Leyendo…" : "Comparar"}</button>
      </form>
      {error && <p role="alert" className="notice warn">{error}</p>}
      {accounts?.length === 0 && <p className="notice">Esta comparación necesita una cuenta de GBM Trading USA.</p>}
      {docs.length > 0 && <p role="status" className="notice">{plural(count("saved"), "estado nuevo", "estados nuevos")}, {plural(count("unchanged"), "ya estaba", "ya estaban")}{count("replaced") > 0 && <>, {plural(count("replaced"), "sustituye a otro del mismo mes", "sustituyen a otros del mismo mes")}</>}.</p>}
      {rejected.length > 0 && <p role="alert" className="notice warn">No son estados mensuales legibles: {rejected.map((d) => d.name).join(", ")}. Las confirmaciones de operaciones no declaran efectivo.</p>}
      {data && data.rows.length === 0 && <section className="card empty"><h2>Todavía no hay estados</h2><p>Elige los PDF mensuales de tu cuenta (los que se llaman «Stmt_…»). Puedes seleccionar varios a la vez.</p></section>}
      {data && data.rows.length > 0 && <section className="data-table" aria-labelledby="efectivo-title">
        <div className="data-table-head">
          <h2 id="efectivo-title">{wrong ? `${plural(wrong, "mes no cuadra", "meses no cuadran")}` : waiting ? `${plural(waiting, "mes espera", "meses esperan")} operaciones que faltan en tu libro` : data.summary.ok ? "Sin diferencias" : "Ningún mes se puede comparar"}</h2>
          <p className="muted small">{data.summary.ok} de {plural(data.rows.length, "mes", "meses")} {data.summary.ok === 1 ? "cuadra" : "cuadran"}. En {data.currency}.</p>
        </div>
        {data.missing.length > 0 && <p className="notice">Sin estado de {data.missing.map(month).join(", ")}: {data.missing.length > 1 ? "esos meses no se comparan" : "ese mes no se compara"}.</p>}
        <div className="tablewrap" tabIndex={0} role="region" aria-label="Efectivo por mes, con desplazamiento">
          <table>
            <caption className="sr">Efectivo al cierre de cada mes</caption>
            <thead><tr><th scope="col">Mes</th><th scope="col" className="num col-wide">Según el estado</th><th scope="col" className="num col-wide">Según tu libro</th><th scope="col" className="num">Diferencia</th><th scope="col">Resultado</th></tr></thead>
            <tbody>{data.rows.map((row) => {
              const [label, tone] = badge(row);
              return <tr key={row.period}>
                <th scope="row">{month(row.period)}</th>
                <td className="num col-wide">{fmtAmount(row.statement, data.currency)}</td>
                <td className="num col-wide">{fmtAmount(row.book, data.currency)}</td>
                <td className="num">{row.difference == null ? "—" : signed(row.difference, data.currency)}
                  <small className="src col-narrow">Estado <span className="nowrap">{fmtAmount(row.statement, data.currency)}</span></small>
                  <small className="src col-narrow">Libro <span className="nowrap">{fmtAmount(row.book, data.currency)}</span></small></td>
                <td><span className={tone}>{label}</span><Detail row={row} currency={data.currency} /></td>
              </tr>;
            })}</tbody>
          </table>
        </div>
        <p className="muted small">Cada mes parte del cierre del estado anterior, así que un error no se arrastra a los siguientes. Se admiten {data.tolerance} {data.currency} por redondeo. Un efectivo negativo es una compra hecha antes de que llegara su depósito. Lo que falte se corrige en <Link href="/movimientos">Movimientos</Link>.</p>
      </section>}
    </main>
  );
}
