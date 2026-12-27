import Inteligencia from "./Inteligencia";

export const metadata = { title: "Inteligencia de portafolio · AI Stock Intelligence" };

/** Otras pantallas enlazan aquí con la pestaña y la emisora (`?tab=trade&ticker=NVDA`). */
export default async function InteligenciaPage({ searchParams }) {
  const { tab, ticker } = await searchParams;
  return <Inteligencia key={`${tab}|${ticker}`} askedTab={typeof tab === "string" ? tab : ""} askedTicker={typeof ticker === "string" ? ticker.toUpperCase().slice(0, 20) : ""} />;
}
