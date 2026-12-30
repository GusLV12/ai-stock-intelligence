import { Suspense } from "react";
import Dashboard, { Loading } from "./Dashboard";

export default function Home() {
  return <Suspense fallback={<Loading />}><Dashboard /></Suspense>;
}
