import Calculadoras from "./Calculadoras";

export const metadata = { title: "Calculadoras · AI Stock Intelligence" };

/** La ficha enlaza aquí con la emisora: `?ticker=NVDA`. */
export default async function CalculadorasPage({ searchParams }) {
  const { ticker } = await searchParams;
  const asked = typeof ticker === "string" ? ticker.toUpperCase() : "";
  return <Calculadoras key={asked} askedTicker={asked} />;
}
