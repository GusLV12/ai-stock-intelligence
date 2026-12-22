/** Marca de la aplicación: la L como escuadra y ejes de una gráfica. Mismo dibujo que app/icon.svg. */
export default function Brand() {
  return (
    <>
      <span className="brand-mark" aria-hidden="true">
        <svg viewBox="0 0 64 64">
          <path d="M13 11h10v30h28v10H13z" fill="currentColor" />
          <path className="brand-trend" d="M29 33l7-8 5.5 5L51 15.5M42.5 14H52v9.5" fill="none" strokeWidth="4.2" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      </span>
      <span className="brand-name">AI Stock<br />Intelligence</span>
    </>
  );
}
