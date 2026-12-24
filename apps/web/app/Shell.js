"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useState } from "react";
import { api, ApiError } from "./lib/api";
import Brand from "./lib/Brand";
import { setThemePreference, useThemePreference } from "./lib/theme";

const ICONS = {
  portafolio: (
    <>
      <rect x="3" y="3" width="7" height="9" rx="1.5" />
      <rect x="14" y="3" width="7" height="5" rx="1.5" />
      <rect x="14" y="12" width="7" height="9" rx="1.5" />
      <rect x="3" y="16" width="7" height="5" rx="1.5" />
    </>
  ),
  movimientos: (
    <>
      <path d="M4 7h13M13 3l4 4-4 4" />
      <path d="M20 17H7M11 13l-4 4 4 4" />
    </>
  ),
  libro: (
    <>
      <path d="M5 4a2 2 0 0 1 2-2h12v18H7a2 2 0 0 0-2 2z" />
      <path d="M5 4v18M9 7h6M9 11h6" />
    </>
  ),
  efectivo: (
    <>
      <rect x="3" y="6" width="18" height="12" rx="2" />
      <circle cx="12" cy="12" r="2.5" />
      <path d="M6.5 12h.01M17.5 12h.01" />
    </>
  ),
  ventas: (
    <>
      <path d="M6 3h12v18l-3-2-3 2-3-2-3 2z" />
      <path d="M9 8h6M9 12h6" />
    </>
  ),
  tecnico: (
    <>
      <path d="M7 4v3M7 17v3M17 3v4M17 15v5" />
      <rect x="5" y="7" width="4" height="10" rx="1" />
      <rect x="15" y="7" width="4" height="8" rx="1" />
    </>
  ),
  fairValue: (
    <>
      <path d="M12 4v16M7 20h10M5 7h14" />
      <path d="M5 7l-3 7a3 3 0 0 0 6 0zM19 7l-3 7a3 3 0 0 0 6 0z" />
    </>
  ),
  screener: <path d="M3 5h18l-7 8v6l-4-2v-4z" />,
  inteligencia: (
    <>
      <path d="M12 3v9h9" />
      <path d="M20.5 15A9 9 0 1 1 9 3.5" />
    </>
  ),
  quant: (
    <>
      <path d="M9 3h6M10 3v6l-5.5 9.5A1.5 1.5 0 0 0 5.8 21h12.4a1.5 1.5 0 0 0 1.3-2.5L14 9V3" />
      <path d="M7.5 15h9" />
    </>
  ),
  paper: (
    <>
      <path d="M6 3h9l4 4v14H6z" />
      <path d="M14 3v5h5M9 13h7M9 17h5" />
    </>
  ),
  calculadoras: (
    <>
      <rect x="5" y="3" width="14" height="18" rx="2" />
      <path d="M8.5 7.5h7M9 12h.01M12 12h.01M15 12h.01M9 16h.01M12 16h.01M15 16h.01" />
    </>
  ),
  asistente: <path d="M4 5h16v11H9l-5 4z" />,
  ajustes: (
    <>
      <path d="M4 7h9M17 7h3M4 17h3M11 17h9" />
      <circle cx="15" cy="7" r="2" />
      <circle cx="9" cy="17" r="2" />
    </>
  ),
};

/* Grupos separados por una línea fina: resumen, análisis, laboratorio y herramientas. */
const GROUPS = [
  [
    ["/", "Portafolio", "portafolio"],
    ["/movimientos", "Movimientos", "movimientos"],
    ["/historial", "Libro desde estados", "libro"],
    ["/efectivo", "Efectivo contra estados", "efectivo"],
    ["/ventas", "Ventas por ejercicio", "ventas"],
  ],
  [
    ["/tecnico", "Técnico", "tecnico"],
    ["/fair-value", "Fair Value", "fairValue"],
    ["/screener", "Screener", "screener"],
    ["/inteligencia", "Inteligencia", "inteligencia"],
  ],
  [
    ["/quant", "Quant Lab", "quant"],
    ["/paper", "Paper trading", "paper"],
  ],
  [
    ["/calculadoras", "Calculadoras", "calculadoras"],
    ["/asistente", "Asistente", "asistente"],
    ["/ajustes", "Ajustes", "ajustes"],
  ],
];

function isActive(pathname, href) {
  return href === "/" ? pathname === "/" : pathname === href || pathname.startsWith(`${href}/`);
}

const THEMES = {
  system: { label: "Tema: automático", next: "light", icon: <><rect x="3" y="4" width="18" height="12" rx="2" /><path d="M8 20h8M12 16v4" /></> },
  light: { label: "Tema: claro", next: "dark", icon: <><circle cx="12" cy="12" r="4" /><path d="M12 3v2M12 19v2M3 12h2M19 12h2M5.6 5.6L7 7M17 17l1.4 1.4M18.4 5.6L17 7M7 17l-1.4 1.4" /></> },
  dark: { label: "Tema: oscuro", next: "system", icon: <path d="M20 14.5A8 8 0 1 1 9.5 4a6.5 6.5 0 0 0 10.5 10.5z" /> },
};

/** Apariencia y sesión: disponibles en todas las pantallas, sin competir con las acciones de cada una. */
function SessionMenu() {
  const router = useRouter();
  const theme = THEMES[useThemePreference()];
  const [error, setError] = useState("");

  async function logout() {
    setError("");
    try {
      await api("/api/v1/auth/logout", { method: "POST" });
    } catch (err) {
      // Con la sesión ya vencida no hay nada que cerrar; cualquier otro fallo la deja abierta y hay que decirlo.
      if (!(err instanceof ApiError && (err.status === 401 || err.status === 403))) {
        setError(`No se pudo cerrar la sesión: ${err.message} Intenta de nuevo.`);
        return;
      }
    }
    router.replace("/login");
  }

  return (
    <div className="sidebar-foot">
      {error && <p role="alert" className="session-error error small">{error}</p>}
      <button type="button" title={theme.label} onClick={() => setThemePreference(theme.next)}>
        <svg viewBox="0 0 24 24" aria-hidden="true">{theme.icon}</svg>
        <span className="lbl">{theme.label}</span>
      </button>
      <button type="button" title="Cerrar sesión" onClick={logout}>
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M14 4H6a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h8M17 8l4 4-4 4M21 12H10" /></svg>
        <span className="lbl">Cerrar sesión</span>
      </button>
    </div>
  );
}

export default function Shell({ children }) {
  const pathname = usePathname();
  // En el teléfono el menú es un panel; se recuerda en qué pantalla se abrió para cerrarlo al navegar.
  const [openAt, setOpenAt] = useState(null);
  const open = openAt === pathname;
  if (pathname === "/login") return children;
  const current = GROUPS.flat().find(([href]) => isActive(pathname, href))?.[1] ?? (pathname.startsWith("/accion/") ? "Ficha" : pathname === "/informe" ? "Informe" : "");

  return (
    <div className="shell">
      <a className="skip" href="#contenido">Saltar al contenido</a>
      <aside className="sidebar" onKeyDown={(e) => { if (e.key === "Escape") setOpenAt(null); }}>
        <Link className="brand" href="/" aria-label="AI Stock Intelligence, inicio">
          <Brand />
        </Link>
        <span className="menu-title" aria-hidden="true">{current}</span>
        <button type="button" className="menu-toggle" aria-expanded={open} aria-controls="menu-lateral" onClick={() => setOpenAt(open ? null : pathname)}>
          <svg viewBox="0 0 24 24" aria-hidden="true">{open ? <path d="M6 6l12 12M18 6L6 18" /> : <path d="M4 7h16M4 12h16M4 17h16" />}</svg>
          Menú
        </button>
        <div id="menu-lateral" className="sidebar-body" data-open={open}>
          <nav aria-label="Menú principal">
            <ul className="sidenav">
              {GROUPS.flatMap((group, gi) => [
                ...(gi > 0 ? [<li key={`sep-${gi}`} className="sep" aria-hidden="true" />] : []),
                ...group.map(([href, label, icon]) => (
                  <li key={href}>
                    <Link href={href} title={label} onClick={() => setOpenAt(null)} aria-current={isActive(pathname, href) ? "page" : undefined}>
                      <svg viewBox="0 0 24 24" aria-hidden="true">{ICONS[icon]}</svg>
                      <span className="lbl">{label}</span>
                    </Link>
                  </li>
                )),
              ])}
            </ul>
          </nav>
          <SessionMenu />
        </div>
      </aside>
      <div className="shell-main" id="contenido" tabIndex={-1}>{children}</div>
    </div>
  );
}
