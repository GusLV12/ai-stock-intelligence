"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { api } from "../lib/api";
import Brand from "../lib/Brand";

export default function LoginForm() {
  const router = useRouter();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [askCode, setAskCode] = useState(false); // la contraseña es correcta y la cuenta usa segundo factor

  async function onSubmit(e) {
    e.preventDefault();
    setError("");
    setBusy(true);
    const form = new FormData(e.currentTarget);
    try {
      const result = await api("/api/v1/auth/login", {
        method: "POST",
        body: { username: form.get("username"), password: form.get("password"), code: form.get("code") ?? undefined },
      });
      if (result.second_factor_required) {
        setAskCode(true);
        setBusy(false);
        return;
      }
      router.replace("/");
    } catch (err) {
      setError(err.message);
      setBusy(false);
    }
  }

  return (
    <form className="card login" onSubmit={onSubmit} aria-labelledby="login-title">
      <div className="brand"><Brand /></div>
      <h1 id="login-title">Iniciar sesión</h1>
      <label>
        Usuario
        <input name="username" autoComplete="username" required autoFocus />
      </label>
      <label>
        Contraseña
        <input name="password" type="password" autoComplete="current-password" required />
      </label>
      {askCode && (
        <label>
          Código de tu app de autenticación
          <input name="code" autoComplete="one-time-code" maxLength={64} required autoFocus aria-describedby="code-help" />
          <small id="code-help" className="muted">También sirve un código de recuperación.</small>
        </label>
      )}
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      <button type="submit" disabled={busy}>
        {busy ? "Entrando…" : "Entrar"}
      </button>
    </form>
  );
}
