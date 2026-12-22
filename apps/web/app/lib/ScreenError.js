/** Aviso cuando una pantalla falla al dibujarse. El detalle técnico queda plegado para no estorbar. */
export default function ScreenError({ error, retry }) {
  const detail = error?.digest ? `Código ${error.digest}` : error?.message;
  return (
    <main className="wrap">
      <section className="card empty" role="alert">
        <h1>Esta pantalla no se pudo mostrar</h1>
        <p>El fallo es de la pantalla, no de tus datos guardados. Lo que estabas escribiendo sin guardar puede haberse perdido.</p>
        <div className="actions">
          <button type="button" onClick={() => retry()}>Reintentar</button>
          {/* Recarga completa a propósito: descarta el estado que falló. */}
          {/* eslint-disable-next-line @next/next/no-location-assign-relative-destination */}
          <button type="button" className="ghost" onClick={() => window.location.assign("/")}>Ir a Portafolio</button>
        </div>
        {detail && <details><summary>Detalle técnico</summary><p className="small">{detail}</p></details>}
      </section>
    </main>
  );
}
