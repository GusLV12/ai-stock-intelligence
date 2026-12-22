/** Marca de la aplicación: la misma en el menú y al iniciar sesión. */
export default function Brand() {
  return (
    <>
      <span className="brand-mark" aria-hidden="true">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
          <path d="M3 17l5-6 4 4 8-9" />
        </svg>
      </span>
      <span className="brand-name">AI Stock<br />Intelligence</span>
    </>
  );
}
