import Icon from "./Icon";

/** Texto con importes: el signo no se separa de su cifra al cambiar de línea (un «−» suelto hace leer una pérdida como ganancia). */
export function KeepSigns({ children }) {
  return String(children).split(/([−+]\$?[\d.,]*\d)/).map((part, i) => (i % 2 ? <span key={i} className="nowrap">{part}</span> : part));
}

/** Cifra con signo precedida por su flecha. El signo ya lo dice con texto; la flecha solo ayuda a recorrer la columna. */
export default function Value({ children }) {
  const sign = typeof children === "string" ? { "+": "up", "−": "down" }[children[0]] : null;
  if (!sign) return children;
  return <><Icon name={sign} className="arrow" /><span className="nowrap">{children}</span></>;
}
