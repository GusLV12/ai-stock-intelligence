"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useState } from "react";
import GoTo from "./GoTo";
import { api, ApiError } from "./lib/api";
import Brand from "./lib/Brand";
import Icon from "./lib/Icon";
import { setThemePreference, useThemePreference } from "./lib/theme";

/* Grupos separados por una línea fina: resumen, análisis, laboratorio y herramientas. */
const GROUPS = [
  [
    ["/", "Portafolio", "portafolio"],
    ["/movimientos", "Movimientos", "movimientos"],
    ["/historial", "Libro desde estados", "libro"],
    ["/efectivo", "Cuadre de efectivo", "efectivo"],
    ["/ventas", "Ventas por ejercicio", "ventas"],
    ["/indice", "Yo contra el S&P 500", "indice"],
    ["/meta", "Meta de inversión", "meta"],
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

const SCREENS = GROUPS.flat();

function isActive(pathname, href) {
  return href === "/" ? pathname === "/" : pathname === href || pathname.startsWith(`${href}/`);
}

const THEMES = {
  system: { label: "Tema: automático", next: "light" },
  light: { label: "Tema: claro", next: "dark" },
  dark: { label: "Tema: oscuro", next: "system" },
};

/** Apariencia y sesión: disponibles en todas las pantallas, sin competir con las acciones de cada una. */
function SessionMenu() {
  const router = useRouter();
  const preference = useThemePreference();
  const theme = THEMES[preference];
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
        <Icon name={preference} size={19} />
        <span className="lbl">{theme.label}</span>
      </button>
      <button type="button" title="Cerrar sesión" onClick={logout}>
        <Icon name="logout" size={19} />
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
  const current = SCREENS.find(([href]) => isActive(pathname, href))?.[1] ?? (pathname.startsWith("/accion/") ? "Ficha" : pathname === "/informe" ? "Informe" : "");

  return (
    <div className="shell">
      <a className="skip" href="#contenido">Saltar al contenido</a>
      <aside className="sidebar" onKeyDown={(e) => { if (e.key === "Escape") setOpenAt(null); }}>
        <Link className="brand" href="/" aria-label="AI Stock Intelligence, inicio">
          <Brand />
        </Link>
        <span className="menu-title" aria-hidden="true">{current}</span>
        <GoTo screens={SCREENS} />
        <button type="button" className="menu-toggle" aria-expanded={open} aria-controls="menu-lateral" onClick={() => setOpenAt(open ? null : pathname)}>
          <Icon name={open ? "close" : "menu"} size={19} />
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
                      <Icon name={icon} size={19} />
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
