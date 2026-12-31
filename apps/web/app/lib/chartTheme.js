import { isDark } from "./theme";

/**
 * Paleta única para los gráficos (lightweight-charts). Los valores replican los tokens de globals.css:
 * si cambias allí --card, --fg, --line, --pos, --neg o --series-*, actualízalos aquí.
 */
const DARK = {
  bg: "#0b0b0b",
  text: "#f2f2f2",
  muted: "#969696", // referencia que acompaña a la serie principal
  grid: "#242424",
  label: "#484848",
  up: "#4ad496",
  down: "#f96f74",
  a: "#f2f2f2",
  b: "#f0c36a",
  c: "#5fd0e8",
  compare: ["#7c6cff", "#e8761e", "#22a6c9", "#c93a8f"],
};

const LIGHT = {
  bg: "#ffffff",
  text: "#141414",
  muted: "#757575",
  grid: "#e9e9e9",
  label: "#555555",
  up: "#067649",
  down: "#b82131",
  a: "#181818",
  b: "#8a5a00",
  c: "#0a7ea4",
  compare: ["#4c3dd0", "#c2540a", "#0a7ea4", "#b0186f"],
};

export function chartPalette() {
  return typeof window !== "undefined" && isDark() ? DARK : LIGHT;
}

/** Dinero en el eje: sin centavos desde 100, para que se lea de un vistazo. */
export const axisCurrency = (v) => `${v < 0 ? "−" : ""}$${Math.abs(v).toLocaleString("es-MX", { maximumFractionDigits: Math.abs(v) >= 100 ? 0 : 2 })}`;

/** Cifras del eje con separador de miles, como en el resto de la app. */
export const axisMoney = (v) => Number(v).toLocaleString("es-MX", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

const compact = new Intl.NumberFormat("es-MX", { notation: "compact", maximumFractionDigits: 1 });
/** Volumen en el eje: «120 M» en vez de «120000000.00». */
export const volumeFormat = { type: "custom", minMove: 1, formatter: (v) => compact.format(v) };

/** Opciones base compartidas por todos los gráficos. */
export function chartOptions(p, height) {
  return {
    height,
    // El crédito que pide la licencia va en Técnico, con su enlace; por eso el logo no aparece sobre cada gráfico.
    layout: { background: { color: p.bg }, textColor: p.muted, fontSize: 12, fontFamily: getComputedStyle(document.body).fontFamily, attributionLogo: false },
    grid: { vertLines: { visible: false }, horzLines: { color: p.grid } },
    rightPriceScale: { borderVisible: false },
    timeScale: { borderVisible: false },
    crosshair: { vertLine: { color: p.muted, width: 1, style: 3, labelBackgroundColor: p.label }, horzLine: { color: p.muted, width: 1, style: 3, labelBackgroundColor: p.label } },
    localization: { locale: "es-MX" }, // meses en español aunque el navegador esté en otro idioma
  };
}
