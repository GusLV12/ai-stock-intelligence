"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { api, ApiError, fmtDate, fmtDateTime } from "../lib/api";
import Loading from "../lib/Loading";
import Backup from "./Backup";
import SecondFactor from "./SecondFactor";

const STATES = { active: ["Activa", "is-on"], revoked: ["Revocada", "is-fail"], expired: ["Vencida", "is-off"] };
const TOGGLES = new Set(["YAHOO_FALLBACK", "MARKET_AUTO_REFRESH"]);
const GAP = { margin: "12px 0" };
const stateOf = (r) => (TOGGLES.has(r.variable) ? (r.configured ? "Activado" : "Desactivado") : r.configured ? "Configurado" : "Sin configurar");
const noSession = (e) => e instanceof ApiError && (e.status === 401 || e.status === 403);

function Preferences({ data, onChange }) {
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  async function send(options, done) {
    setBusy(true); setMessage(""); setError("");
    try { await api("/api/v1/settings/preferences", options); await onChange(); setMessage(done); } catch (err) { setError(err.message); }
    setBusy(false);
  }
  function submit(event) {
    event.preventDefault();
    const f = new FormData(event.currentTarget);
    send({ method: "POST", body: { yahoo: f.has("yahoo"), auto_refresh: f.has("auto_refresh"), ollama_model: f.get("ollama_model").trim() } }, "Cambios guardados. Ya se aplican.");
  }
  return <details style={GAP}><summary>Cambiar proveedores y modelo</summary>
    <form className="form" onSubmit={submit} aria-label="Cambiar proveedores y modelo" key={JSON.stringify(data)}>
      <fieldset><legend>Precios</legend>
        <label className="check"><input type="checkbox" name="yahoo" defaultChecked={data.yahoo} /> Usar Yahoo (no oficial)</label>
        <label className="check"><input type="checkbox" name="auto_refresh" defaultChecked={data.auto_refresh} /> Actualizar precios y cierres al abrir el portafolio</label>
        <p className="muted small">Sin Yahoo no hay historial nuevo ni velas intradía, y el buscador solo usa Twelve Data.</p></fieldset>
      <fieldset><legend>Asistente</legend>
        <label className="field"><span>Modelo de Ollama</span><input name="ollama_model" defaultValue={data.ollama_model} maxLength={100} required />
          <small className="muted">Debe estar descargado. Pruébalo con el banco de preguntas antes de usarlo con tu cartera.</small></label></fieldset>
      <div className="actions"><button type="submit" disabled={busy}>Guardar cambios</button>
        {data.changed && <button type="button" className="ghost" disabled={busy} onClick={() => send({ method: "DELETE" }, "Vuelven a valer los valores del archivo .env.")}>Volver a los valores de .env</button>}</div>
    </form>
    {message && <p role="status">{message}</p>}
    {error && <p className="error" role="alert">{error}</p>}
  </details>;
}

function Configuration({ data, onChange }) {
  return <section className="card" aria-labelledby="config-title">
    <h2 id="config-title">Proveedores y servicios</h2>
    <p className="muted small">Las claves viven en el archivo .env del servidor. Aquí solo se ve si existen; para cambiarlas, edita ese archivo y reinicia la app. Lo demás se cambia abajo.</p>
    <div className="tablewrap" style={GAP}><table><caption className="sr">Configuración del servidor</caption>
      <thead><tr><th>Servicio</th><th>Estado</th><th>Variable</th><th>Notas</th></tr></thead>
      <tbody>{data.configuration.map((r) => <tr key={r.variable}><th scope="row">{r.label}</th>
        <td><span className={`badge ${r.configured ? "is-on" : "is-off"}`}>{stateOf(r)}</span></td>
        <td><code>{r.variable}</code></td><td>{r.detail}</td></tr>)}</tbody></table></div>
    <Preferences data={data.preferences} onChange={onChange} />
    <p className="muted small">Moneda de presentación: {data.presentation_currency}. Base de datos: {data.database === "sqlite" ? "SQLite local" : "PostgreSQL"}.</p>
  </section>;
}

function Sessions({ data, onChange }) {
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  async function close() {
    setBusy(true); setMessage("");
    try {
      const { closed } = await api("/api/v1/settings/close-other-sessions", { method: "POST" });
      setMessage(closed === 1 ? "Se cerró 1 sesión." : `Se cerraron ${closed} sesiones.`);
      await onChange();
    } catch (error) { setMessage(error.message); }
    setBusy(false);
  }
  return <section className="card" aria-labelledby="sessions-title">
    <h2 id="sessions-title">Sesiones</h2>
    <p>Usuario {data.username}. Cada sesión dura {data.session_hours} horas. Otras sesiones abiertas: <strong>{data.other_sessions}</strong>.</p>
    <button type="button" className="ghost" onClick={close} disabled={busy || !data.other_sessions}>Cerrar las demás sesiones</button>
    {message && <p role="status">{message}</p>}
  </section>;
}

function NewKey({ scopes, accounts, onCreated }) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function submit(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const f = new FormData(form);
    setBusy(true); setError("");
    try {
      const created = await api("/api/v1/settings/mcp-keys", { method: "POST", body: {
        name: f.get("name"), scopes: f.getAll("scopes"), accounts: f.getAll("accounts").map(Number), days: Number(f.get("days")), password: f.get("password"),
      } });
      form.reset();
      onCreated(created);
    } catch (err) { setError(err.message); form.elements.password.value = ""; }
    setBusy(false);
  }
  return <details style={GAP}><summary>Crear una clave</summary>
    <form className="form" onSubmit={submit} aria-label="Crear clave MCP">
      <fieldset><legend>Datos</legend>
        <label className="field"><span>Nombre</span><input name="name" maxLength={100} placeholder="Portátil" required /></label>
        <label className="field"><span>Vigencia (días)</span><input name="days" type="number" min="1" max="365" defaultValue="90" required /></label>
      </fieldset>
      <fieldset><legend>Permisos (solo lectura)</legend>{scopes.map((s) => <label className="check" key={s.id}><input type="checkbox" name="scopes" value={s.id} /> {s.label}</label>)}</fieldset>
      <fieldset><legend>Cuentas que podrá leer</legend>{accounts.map((a) => <label className="check" key={a.id}><input type="checkbox" name="accounts" value={a.id} /> {a.name}</label>)}
        {!accounts.length && <p className="muted">Primero registra una cuenta de inversión.</p>}</fieldset>
      <fieldset><legend>Confirmación</legend><label className="field"><span>Tu contraseña</span><input name="password" type="password" autoComplete="current-password" required /></label></fieldset>
      {error && <p className="error" role="alert">{error}</p>}
      <button type="submit" disabled={busy || !accounts.length}>{busy ? "Creando…" : "Crear clave"}</button>
    </form></details>;
}

function McpKeys({ data, accounts, onChange }) {
  const [created, setCreated] = useState(null);
  const [message, setMessage] = useState("");
  const [asking, setAsking] = useState(null);
  async function revoke(key) {
    setMessage("");
    try {
      await api(`/api/v1/settings/mcp-keys/${key.id}/revoke`, { method: "POST" });
      setMessage(`Se revocó «${key.name}». Deja de funcionar desde la siguiente llamada.`);
      if (created?.id === key.id) setCreated(null);
      await onChange();
    } catch (error) { setMessage(error.message); }
    setAsking(null);
  }
  async function copy() {
    try { await navigator.clipboard.writeText(created.key); setMessage("Clave copiada."); } catch { setMessage("No se pudo copiar; selecciónala y cópiala a mano."); }
  }
  return <section className="card" aria-labelledby="mcp-title">
    <h2 id="mcp-title">Claves MCP</h2>
    <p className="muted small">Permiten que un asistente externo lea lo que autorices. No pueden modificar nada ni operar.</p>
    {created && <div className="notice" role="status"><p><strong>Guarda ahora la clave de «{created.name}».</strong> No se volverá a mostrar.</p>
      <p><code style={{ overflowWrap: "anywhere" }}>{created.key}</code></p>
      <div className="actions"><button type="button" onClick={copy}>Copiar</button><button type="button" className="ghost" onClick={() => setCreated(null)}>Ya la guardé</button></div></div>}
    {message && <p role="status">{message}</p>}
    {data.keys.length === 0 ? <p className="muted">No hay claves.</p> : <div className="tablewrap" style={GAP}><table><caption className="sr">Claves MCP</caption>
      <thead><tr><th>Nombre</th><th>Estado</th><th>Permisos</th><th>Cuentas</th><th>Vence</th><th>Último uso</th><th>Acciones</th></tr></thead>
      <tbody>{data.keys.map((k) => <tr key={k.id}><th scope="row">{k.name} <span className="muted small">{k.oauth ? "OAuth" : `${k.prefix}…`}</span></th>
        <td><span className={`badge ${STATES[k.state][1]}`}>{STATES[k.state][0]}</span></td><td>{k.scopes.join(", ")}</td><td>{k.accounts.join(", ")}</td>
        <td>{fmtDate(k.expires_at)}</td><td>{k.last_used_at ? fmtDateTime(k.last_used_at) : "Sin uso"}</td>
        <td>{k.state === "active" && (asking === k.id
          ? <span className="actions"><button type="button" onClick={() => revoke(k)}>Confirmar</button><button type="button" className="ghost" onClick={() => setAsking(null)}>Cancelar</button></span>
          : <button type="button" className="ghost" onClick={() => setAsking(k.id)} aria-label={`Revocar ${k.name}`}>Revocar</button>)}</td></tr>)}</tbody></table></div>}
    <NewKey scopes={data.scopes} accounts={accounts} onCreated={(key) => { setCreated(key); setMessage(""); onChange().catch((e) => setMessage(e.message)); }} />
    {data.recent.length > 0 && <details style={GAP}><summary>Últimas llamadas ({data.recent.length})</summary><div className="tablewrap" style={GAP}><table><caption className="sr">Últimas llamadas MCP</caption>
      <thead><tr><th>Fecha</th><th>Clave</th><th>Herramienta</th><th>Resultado</th></tr></thead>
      <tbody>{data.recent.map((c) => <tr key={c.id}><td>{fmtDateTime(c.at)}</td><td>{c.key}</td><td><code>{c.tool}</code></td><td>{c.status}</td></tr>)}</tbody></table></div></details>}
  </section>;
}

async function fetchAll() {
  const [settings, mcp, accounts] = await Promise.all([api("/api/v1/settings"), api("/api/v1/settings/mcp-keys"), api("/api/v1/accounts")]);
  return { settings, mcp, accounts: Array.isArray(accounts) ? accounts : accounts.results ?? [] };
}

export default function Ajustes() {
  const router = useRouter();
  const [state, setState] = useState({});
  const [error, setError] = useState("");
  const load = async () => setState(await fetchAll());
  useEffect(() => {
    fetchAll().then(setState).catch((e) => { if (noSession(e)) router.replace("/login"); else setError(e.message); });
  }, [router]);
  return <main className="wrap"><header className="top"><div><h1>Ajustes</h1><p className="muted">Configuración, sesiones y accesos de solo lectura.</p></div></header>
    {error && <p className="error" role="alert">{error}</p>}
    {!state.settings && !error && <Loading rows={[240, 100, 200]} />}
    {state.settings && <><Configuration data={state.settings} onChange={load} /><Backup /><Sessions data={state.settings} onChange={load} /><SecondFactor data={state.settings.second_factor} onChange={load} /><McpKeys data={state.mcp} accounts={state.accounts} onChange={load} /></>}
  </main>;
}
