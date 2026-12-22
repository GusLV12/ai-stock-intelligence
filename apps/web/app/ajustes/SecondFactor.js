"use client";

import { useState } from "react";
import { api } from "../lib/api";

const GAP = { margin: "12px 0" };
const BASE = "/api/v1/settings/second-factor";

function Password() {
  return <label className="field"><span>Tu contraseña</span><input name="password" type="password" autoComplete="current-password" required /></label>;
}

function Code({ label, hint }) {
  return <label className="field"><span>{label}</span><input name="code" autoComplete="one-time-code" maxLength={64} required />{hint && <small className="muted">{hint}</small>}</label>;
}

/** Código de una app de autenticación al entrar. Es opcional; la clave y los códigos de recuperación se ven una sola vez. */
export default function SecondFactor({ data, onChange }) {
  const [setup, setSetup] = useState(null); // clave generada, a falta de confirmarla
  const [recovery, setRecovery] = useState(null);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const submit = (path, done) => async (event) => {
    event.preventDefault();
    const form = event.currentTarget;
    setBusy(true); setError(""); setMessage("");
    try {
      await done(await api(`${BASE}/${path}`, { method: "POST", body: Object.fromEntries(new FormData(form)) }));
    } catch (err) {
      setError(err.message);
      form.reset();
    }
    setBusy(false);
  };
  const start = submit("start", async (result) => setSetup(result));
  const confirm = submit("confirm", async (result) => { setSetup(null); setRecovery(result.recovery_codes); await onChange(); });
  const disable = submit("disable", async () => { setRecovery(null); setMessage("Segundo factor desactivado."); await onChange(); });
  async function copy() {
    try { await navigator.clipboard.writeText(recovery.join("\n")); setMessage("Códigos copiados."); } catch { setMessage("No se pudieron copiar; selecciónalos y cópialos a mano."); }
  }

  return <section className="card" aria-labelledby="factor-title">
    <h2 id="factor-title">Segundo factor</h2>
    <p>Estado: <span className={`badge ${data.enabled ? "is-on" : "is-off"}`}>{data.enabled ? "Activado" : "Desactivado"}</span></p>
    <p className="muted small">Al entrar pide, además de la contraseña, un código de una app de autenticación de tu teléfono. Es opcional.</p>
    {recovery && <div className="notice" role="status"><p><strong>Guarda ahora estos códigos de recuperación.</strong> Cada uno sirve una vez para entrar sin el teléfono. No se volverán a mostrar.</p>
      <ul>{recovery.map((code) => <li key={code}><code>{code}</code></li>)}</ul>
      <div className="actions"><button type="button" onClick={copy}>Copiar</button><button type="button" className="ghost" onClick={() => { setRecovery(null); setMessage(""); }}>Ya los guardé</button></div></div>}
    {message && <p role="status">{message}</p>}
    {error && <p className="error" role="alert">{error}</p>}
    {!data.enabled && !setup && <details style={GAP}><summary>Activar</summary>
      <form className="form" onSubmit={start} aria-label="Activar segundo factor"><fieldset><legend>Confirmación</legend><Password /></fieldset>
        <button type="submit" disabled={busy}>Generar clave</button></form></details>}
    {!data.enabled && setup && <form className="form" onSubmit={confirm} aria-label="Confirmar segundo factor">
      <p>En tu app de autenticación elige «Introducir clave manualmente», de tipo «basada en tiempo», y escribe esta clave:</p>
      <p><code style={{ overflowWrap: "anywhere" }}>{setup.secret.match(/.{1,4}/g).join(" ")}</code></p>
      <p className="muted small">Si la app está en este mismo equipo, puedes <a href={setup.uri}>abrirla con la clave puesta</a>.</p>
      <fieldset><legend>Comprobación</legend><Code label="Código de 6 dígitos" /></fieldset>
      <div className="actions"><button type="submit" disabled={busy}>Activar segundo factor</button><button type="button" className="ghost" onClick={() => { setSetup(null); setError(""); }}>Cancelar</button></div>
    </form>}
    {data.enabled && <><p>Códigos de recuperación sin usar: <strong>{data.recovery_left}</strong>.{data.recovery_left < 3 && " Para tener nuevos, desactiva el segundo factor y vuelve a activarlo."}</p>
      <details style={GAP}><summary>Desactivar</summary>
        <form className="form" onSubmit={disable} aria-label="Desactivar segundo factor"><fieldset><legend>Confirmación</legend><Password /><Code label="Código" hint="De tu app o uno de recuperación" /></fieldset>
          <button type="submit" disabled={busy}>Desactivar segundo factor</button></form></details></>}
  </section>;
}
