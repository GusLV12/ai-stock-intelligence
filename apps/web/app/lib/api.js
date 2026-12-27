// Cliente mínimo del backend. Todo va a /api/* (proxy de Next hacia Django, mismo origen).

export class ApiError extends Error {
  constructor(status, message, code) {
    super(message);
    this.status = status;
    this.code = code; // motivo que la pantalla puede atender, p. ej. «far_price»
  }
}

async function csrfToken() {
  const r = await fetch("/api/v1/auth/csrf", { cache: "no-store" });
  if (!r.ok) throw new ApiError(r.status, "No se pudo iniciar la sesión segura.");
  return (await r.json()).csrf_token;
}

function messageFrom(data, fallback) {
  if (data && typeof data === "object") {
    const first = data.detail ?? Object.values(data)[0];
    if (typeof first === "string") return first;
    if (Array.isArray(first) && typeof first[0] === "string") return first[0];
  }
  return fallback;
}

export async function api(path, { method = "GET", body } = {}) {
  const headers = {};
  if (method !== "GET") {
    // Django rota el token tras el login, así que se pide uno fresco en cada escritura.
    headers["X-CSRFToken"] = await csrfToken();
    headers["Content-Type"] = "application/json";
  }
  let res;
  try {
    res = await fetch(path, {
      method,
      headers,
      body: body ? JSON.stringify(body) : undefined,
      cache: "no-store",
    });
  } catch {
    throw new ApiError(0, "No se pudo conectar con el servidor.");
  }
  if (res.status === 204) return null;
  const data = await res.json().catch(() => null);
  if (!res.ok) {
    const fallback =
      res.status === 429 ? "Demasiados intentos. Espera un minuto." : `Error ${res.status}`;
    throw new ApiError(res.status, messageFrom(data, fallback), data?.code);
  }
  return data;
}

// El $ distingue el dinero de los títulos y los porcentajes. Vale para dólares y pesos, así que cada bloque dice cuál es;
// otra moneda, o una desconocida, va sin símbolo para no confundirla. Por eso ninguna función supone dólares.
const symbol = (currency) => (currency === "USD" || currency === "MXN" ? "$" : "");
const amount = (value, currency, format) => {
  if (value == null) return "—";
  const text = format(Math.abs(Number(value)));
  return `${Number(value) < 0 && /[1-9]/.test(text) ? "−" : ""}${symbol(currency)}${text}`; // sin «−$0.00»
};

/** Importe con $ y sin código: el bloque ya declara la moneda. */
export const fmtAmount = (value, currency) => amount(value, currency, fmtNumber);

/** Precio por título con $: hasta cuatro decimales. */
export const fmtQuote = (value, currency) => amount(value, currency, fmtPrice);
/** Importe tal como viene en un archivo o un balance: con $ y sin redondear ni añadir decimales. */
export const fmtExact = (value, currency) => amount(value, currency, fmtQty);

/** Importe suelto, con su moneda: "$1,234.50 USD". */
export const fmtMoney = (value, currency) => (value == null ? "—" : `${fmtAmount(value, currency)} ${currency ?? ""}`.trim());

// Signo explícito: la ganancia o pérdida no depende solo del color. La flecha la pone <Value>.
export function fmtSigned(value, suffix = "", prefix = "") {
  if (value == null) return "—";
  const text = fmtNumber(Math.abs(Number(value)));
  const sign = /[1-9]/.test(text) ? (Number(value) > 0 ? "+" : "−") : "";
  return `${sign}${prefix}${text}${suffix}`;
}

/** Ganancia o pérdida en dinero: "+$160.00". */
export const fmtGain = (value, currency) => fmtSigned(value, "", symbol(currency));

// Cifra sin símbolo: múltiplos, porcentajes y lo que no es dinero.
export function fmtNumber(value) {
  if (value == null) return "—";
  return Number(value).toLocaleString("es-MX", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

// Precio por título: dos decimales como mínimo y hasta cuatro cuando los trae.
export function fmtPrice(value) {
  if (value == null) return "—";
  return Number(value).toLocaleString("es-MX", { minimumFractionDigits: 2, maximumFractionDigits: 4 });
}

// Títulos: quita ceros sobrantes ("4.500000" -> "4.5") sin redondear ni perder decimales reales.
export function fmtQty(value) {
  if (value == null) return "—";
  const m = String(value).match(/^([+-]?)(\d+)(?:\.(\d+))?$/);
  if (!m) return Number.isFinite(Number(value)) ? String(Number(value)) : String(value);
  const decimals = (m[3] ?? "").replace(/0+$/, "");
  return `${m[1]}${m[2].replace(/\B(?=(\d{3})+$)/g, ",")}${decimals ? `.${decimals}` : ""}`;
}

const dateTime = new Intl.DateTimeFormat("es-MX", { dateStyle: "medium", timeStyle: "short" });
const dateOnly = new Intl.DateTimeFormat("es-MX", { dateStyle: "medium" });

export const fmtDateTime = (value) => (value == null ? "—" : dateTime.format(new Date(value)));
export const fmtDate = (value) => (value == null ? "—" : dateOnly.format(new Date(value)));


// Fecha de mercado sin hora ("2026-12-11"): se lee en UTC para que no se recorra un día.
const dayOnly = new Intl.DateTimeFormat("es-MX", { dateStyle: "medium", timeZone: "UTC" });
export const fmtDay = (iso) => (iso == null ? "—" : dayOnly.format(new Date(`${String(iso).slice(0, 10)}T00:00:00Z`)));

// Antigüedad legible: horas hasta dos días y después días completos.
export function fmtAge(hours) {
  if (hours == null) return "—";
  const h = Number(hours);
  if (h < 1) return "menos de 1 h";
  return h < 48 ? `${Math.floor(h)}\u00a0h` : `${Math.floor(h / 24)}\u00a0días`;
}

const PROVIDERS = {
  GBM_REPORT: "reporte de GBM",
  BANXICO_FIX: "Banxico FIX",
  TWELVE_DATA: "Twelve Data",
  YAHOO_UNOFFICIAL: "Yahoo (no oficial)",
  MANUAL: "captura manual",
  SEC_EDGAR: "SEC",
  CSV: "archivo CSV",
  XLSX: "archivo Excel",
};
/** De qué periodo es un múltiplo `recent`: los últimos 12 meses o el último ejercicio. */
export const basisLabel = (recent) => `${recent.basis === "TTM" ? "12 meses al" : "Año al"} ${fmtDay(recent.period_end)}`;

export const providerLabel = (code) => PROVIDERS[code] ?? code;

/** Cantidad con su palabra en singular o plural: «1 precio», «3 precios». */
export const plural = (n, one, many) => `${n} ${Number(n) === 1 ? one : many}`;

/** Operaciones de los PDF que faltan en el libro: las que la evolución ya cuenta y las que no puede contar. */
export const fromPdfNote = (d) => d && `Incluye ${plural(d.count, "operación", "operaciones")} de ${d.tickers} de tus PDF que todavía no ${d.count === 1 ? "está" : "están"} en tu libro.`;
export const notCountedNote = (d) => d && `Estas cifras no cuentan ${plural(d.count, "operación", "operaciones")} de ${d.tickers} de tus PDF que no ${d.count === 1 ? "está" : "están"} en tu libro, así que pueden estar incompletas.`;

export function signClass(value) {
  const n = Number(value);
  return n > 0 ? "pos" : n < 0 ? "neg" : "";
}

/**
 * Número escrito por una persona, como texto para el servidor. En México la coma separa miles: "10,000" es diez mil.
 * Una coma que no puede separar miles se toma como decimal ("7,5" -> "7.5", "0,125" -> "0.125"). Vacío: undefined.
 */
export function numText(value) {
  const t = String(value ?? "").trim();
  if (t === "") return undefined;
  return /^[+-]?[1-9]\d{0,2}(,\d{3})+(\.\d*)?$/.test(t) ? t.replaceAll(",", "") : t.replace(",", ".");
}

// "7.5" -> "0.075" sin pasar por números de punto flotante (evita 0.07099999…).
export function pctToDecimal(text) {
  const t = numText(text) ?? "";
  if (!/^-?\d+(\.\d+)?$/.test(t)) return t; // que el backend valide lo que no sea número
  const neg = t.startsWith("-");
  const [int, frac = ""] = t.replace("-", "").split(".");
  const decimals = frac.length + 2; // dividir entre 100 desplaza el punto dos lugares
  const padded = (int + frac).padStart(decimals + 1, "0");
  const cut = padded.length - decimals;
  return `${neg ? "-" : ""}${padded.slice(0, cut)}.${padded.slice(cut)}`;
}

// Descarga una respuesta no JSON (p. ej. CSV) de un POST protegido con CSRF.
export async function apiDownload(path, body) {
  const token = await csrfToken();
  let res;
  try {
    res = await fetch(path, {
      method: "POST",
      headers: { "X-CSRFToken": token, "Content-Type": "application/json" },
      body: JSON.stringify(body),
      cache: "no-store",
    });
  } catch {
    throw new ApiError(0, "No se pudo conectar con el servidor.");
  }
  if (!res.ok) {
    const data = await res.json().catch(() => null);
    throw new ApiError(res.status, messageFrom(data, `Error ${res.status}`));
  }
  return res.blob();
}

// Sube un archivo (multipart) a un endpoint protegido con CSRF; devuelve el JSON de la respuesta.
export async function apiUpload(path, file, fields = {}) {
  const token = await csrfToken();
  const form = new FormData();
  if (Array.isArray(file)) {
    for (const item of file) form.append("files", item);
  } else form.append("file", file);
  for (const [name, value] of Object.entries(fields)) form.append(name, String(value));
  let res;
  try {
    res = await fetch(path, { method: "POST", headers: { "X-CSRFToken": token }, body: form, cache: "no-store" });
  } catch {
    throw new ApiError(0, "No se pudo conectar con el servidor.");
  }
  const data = await res.json().catch(() => null);
  if (!res.ok) {
    const rows = Array.isArray(data?.errors) ? data.errors.slice(0, 5).map((e) => `fila ${e.row}: ${e.error}`).join("; ") : "";
    throw new ApiError(res.status, [messageFrom(data, `Error ${res.status}`), rows].filter(Boolean).join(" — "));
  }
  return data;
}

// Descarga un archivo con GET (p. ej. CSV de una corrida).
export async function apiDownloadGet(path) {
  let res;
  try {
    res = await fetch(path, { cache: "no-store" });
  } catch {
    throw new ApiError(0, "No se pudo conectar con el servidor.");
  }
  if (!res.ok) {
    const data = await res.json().catch(() => null);
    throw new ApiError(res.status, messageFrom(data, `Error ${res.status}`));
  }
  return res.blob();
}
