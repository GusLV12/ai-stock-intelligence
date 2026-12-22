/** Silueta mientras llegan los datos: ocupa el lugar aproximado de lo que viene para que la pantalla no salte. */
export default function Loading({ label = "Cargando…", rows = [120], className = "" }) {
  return (
    <div className={`loading ${className}`.trim()}>
      <p className="sr" role="status">{label}</p>
      {rows.map((height, i) => <div key={i} className="skeleton" style={{ height }} aria-hidden="true" />)}
    </div>
  );
}
