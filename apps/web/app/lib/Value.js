import Icon from "./Icon";

/** Cifra con signo precedida por su flecha. El signo ya lo dice con texto; la flecha solo ayuda a recorrer la columna. */
export default function Value({ children }) {
  const sign = typeof children === "string" ? { "+": "up", "−": "down" }[children[0]] : null;
  if (!sign) return children;
  return <><Icon name={sign} className="arrow" /><span className="nowrap">{children}</span></>;
}
