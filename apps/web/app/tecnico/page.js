import Terminal from "./Terminal";

export const metadata = { title: "Terminal técnica · AI Stock Intelligence" };

/** Otras pantallas enlazan aquí con la emisora (`?ticker=NVDA`) o la pestaña (`?tab=alerts`). */
export default async function TecnicoPage({ searchParams }) {
  const { ticker, tab } = await searchParams;
  return <Terminal key={`${ticker}|${tab}`} askedTicker={typeof ticker === "string" ? ticker.toUpperCase() : ""} askedTab={typeof tab === "string" ? tab : ""} />;
}
