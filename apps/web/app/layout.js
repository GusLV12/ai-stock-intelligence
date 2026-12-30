import localFont from "next/font/local";
import "./globals.css";
import Shell from "./Shell";
import { MotionProvider } from "./lib/Motion";
import { BAR_COLORS, THEME_SCRIPT } from "./lib/themeScript";

/** Viaja con la app (paquete de npm, licencia OFL): no se pide nada a internet al abrirla. */
const atkinson = localFont({
  src: "../node_modules/@fontsource-variable/atkinson-hyperlegible-next/files/atkinson-hyperlegible-next-latin-wght-normal.woff2",
  weight: "200 800",
  variable: "--font-atkinson",
  display: "swap",
});

export const metadata = {
  title: "AI Stock Intelligence",
  description: "Plataforma personal de inteligencia bursátil",
  icons: { icon: { url: "/icon.svg", type: "image/svg+xml", sizes: "any" }, apple: "/apple-touch-icon.png" },
};

export const viewport = {
  themeColor: [
    { media: "(prefers-color-scheme: dark)", color: BAR_COLORS.dark },
    { media: "(prefers-color-scheme: light)", color: BAR_COLORS.light },
  ],
};

export default function RootLayout({ children }) {
  return (
    <html lang="es-MX" className={atkinson.variable} suppressHydrationWarning>
      <body>
        <script dangerouslySetInnerHTML={{ __html: THEME_SCRIPT }} />
        <MotionProvider><Shell>{children}</Shell></MotionProvider>
      </body>
    </html>
  );
}
