/** La flecha de `fmtSigned` va en un span aparte para que no se dibuje más grande que las cifras. */
export default function Value({ children }) {
  const m = typeof children === "string" ? children.match(/^([▲▼•])\s(.*)$/) : null;
  if (!m) return children;
  return (
    <>
      <span className="arrow" aria-hidden="true">{m[1]}</span>
      {m[2]}
    </>
  );
}
