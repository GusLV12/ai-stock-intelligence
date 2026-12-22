/** Qué traerá un resultado y cómo leerlo, mientras aún no hay ninguno. Nunca lleva cifras de ejemplo. */
export default function ResultGuide({ title, lead, items, note, children }) {
  return (
    <section className="card result-guide">
      <h2>{title}</h2>
      <p className="muted">{lead}</p>
      <dl>{items.map(([term, text]) => <div key={term}><dt>{term}</dt><dd>{text}</dd></div>)}</dl>
      {children}
      {note && <p className="muted small">{note}</p>}
    </section>
  );
}
