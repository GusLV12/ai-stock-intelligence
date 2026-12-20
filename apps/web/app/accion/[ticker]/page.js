import Ficha from "../Ficha";

export async function generateMetadata({ params }) {
  const { ticker } = await params;
  return { title: `${decodeURIComponent(ticker).toUpperCase()} · AI Stock Intelligence` };
}

export default async function AccionPage({ params }) {
  const { ticker } = await params;
  return <Ficha ticker={decodeURIComponent(ticker).toUpperCase()} />;
}
