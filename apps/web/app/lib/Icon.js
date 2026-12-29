import {
  ArrowDownRight, ArrowLeftRight, ArrowUpRight, Banknote, BookText, Calculator, ChartCandlestick, ChartPie, ChevronDown, Download, FileText, FlaskConical,
  Funnel, Info, LayoutDashboard, LogOut, Menu, MessageSquare, Monitor, Moon, Printer, ReceiptText, Scale, Search, SlidersHorizontal, Star, Sun,
  Target, TrendingUp, Upload, X,
} from "lucide-react";

/** Todos los iconos de la app salen de aquí, con el mismo trazo; el logo es aparte (lib/Brand.js). */
const ICONS = {
  // Menú
  portafolio: LayoutDashboard, movimientos: ArrowLeftRight, libro: BookText, efectivo: Banknote, ventas: ReceiptText, meta: Target, indice: TrendingUp, tecnico: ChartCandlestick,
  fairValue: Scale, screener: Funnel, inteligencia: ChartPie, quant: FlaskConical, paper: FileText, calculadoras: Calculator,
  asistente: MessageSquare, ajustes: SlidersHorizontal, system: Monitor, light: Sun, dark: Moon, logout: LogOut, menu: Menu,
  // Acciones y estados
  search: Search, close: X, info: Info, star: Star, upload: Upload, download: Download, print: Printer,
  sort: ChevronDown, up: ArrowUpRight, down: ArrowDownRight,
};

/** Icono decorativo: el nombre accesible lo pone siempre el texto o el botón que lo acompaña. */
export default function Icon({ name, size = 16, filled = false, className = "" }) {
  const Drawing = ICONS[name];
  return <Drawing className={`icon ${className}`.trim()} size={size} strokeWidth={1.8} fill={filled ? "currentColor" : "none"} aria-hidden="true" />;
}
