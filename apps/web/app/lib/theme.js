"use client";

import { useSyncExternalStore } from "react";
import { THEME_KEY as KEY } from "./themeScript";

/** Preferencia de apariencia: "system" sigue al dispositivo; las otras dos se guardan en este navegador. */
const EVENT = "asi-theme-change";
const DARK = "(prefers-color-scheme: dark)";

function subscribe(notify) {
  const media = window.matchMedia(DARK);
  media.addEventListener("change", notify);
  window.addEventListener(EVENT, notify);
  return () => {
    media.removeEventListener("change", notify);
    window.removeEventListener(EVENT, notify);
  };
}

const readPreference = () => document.documentElement.dataset.theme ?? "system";

export function isDark() {
  const preference = readPreference();
  return preference === "system" ? window.matchMedia(DARK).matches : preference === "dark";
}

export function setThemePreference(value) {
  if (value === "system") delete document.documentElement.dataset.theme;
  else document.documentElement.dataset.theme = value;
  try {
    if (value === "system") localStorage.removeItem(KEY);
    else localStorage.setItem(KEY, value);
  } catch {
    // Sin almacenamiento (modo privado) el tema dura lo que dure la página.
  }
  window.dispatchEvent(new Event(EVENT));
}

export const useThemePreference = () => useSyncExternalStore(subscribe, readPreference, () => "system");

/** "dark" o "light" ya resuelto; las gráficas lo usan para volver a dibujarse al cambiar. */
export const useResolvedTheme = () =>
  useSyncExternalStore(subscribe, () => (isDark() ? "dark" : "light"), () => "light");
