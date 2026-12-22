import Link from "next/link";

export const metadata = { title: "Página no encontrada · AI Stock Intelligence" };

export default function NotFound() {
  return (
    <main className="wrap">
      <section className="card empty">
        <h1>Esta página no existe</h1>
        <p>La dirección está mal escrita o la pantalla cambió de lugar. Tus datos no se tocaron.</p>
        <div className="actions"><Link href="/">Ir a Portafolio</Link></div>
      </section>
    </main>
  );
}
