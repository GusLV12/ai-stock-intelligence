"use client";

import { useEffect } from "react";
import "./globals.css";
import ScreenError from "./lib/ScreenError";
import { THEME_KEY } from "./lib/themeScript";

/** Último recurso: sustituye a todo el documento cuando falla el armazón (menú incluido). */
export default function GlobalError({ error, retry }) {
  useEffect(() => {
    console.error(error);
    try {
      const theme = localStorage.getItem(THEME_KEY);
      if (theme === "light" || theme === "dark") document.documentElement.dataset.theme = theme;
    } catch {
      // Sin almacenamiento se usa el tema del dispositivo.
    }
  }, [error]);
  return (
    <html lang="es-MX">
      <body>
        <title>Error · AI Stock Intelligence</title>
        <div className="center"><ScreenError error={error} retry={retry} /></div>
      </body>
    </html>
  );
}
