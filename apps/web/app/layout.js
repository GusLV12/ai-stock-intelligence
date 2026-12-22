import "./globals.css";
import Shell from "./Shell";
import { MotionProvider } from "./lib/Motion";
import { THEME_SCRIPT } from "./lib/themeScript";

export const metadata = {
  title: "AI Stock Intelligence",
  description: "Plataforma personal de inteligencia bursátil",
  icons: { icon: { url: "/icon.svg", type: "image/svg+xml", sizes: "any" }, apple: "/apple-touch-icon.png" },
};

export const viewport = {
  themeColor: [
    { media: "(prefers-color-scheme: dark)", color: "#0b0c12" },
    { media: "(prefers-color-scheme: light)", color: "#f4f5f9" },
  ],
};

export default function RootLayout({ children }) {
  return (
    <html lang="es-MX" suppressHydrationWarning>
      <body>
        <script dangerouslySetInnerHTML={{ __html: THEME_SCRIPT }} />
        <MotionProvider><Shell>{children}</Shell></MotionProvider>
      </body>
    </html>
  );
}
