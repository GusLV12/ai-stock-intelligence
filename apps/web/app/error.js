"use client";

import { useEffect } from "react";
import ScreenError from "./lib/ScreenError";

export default function PageError({ error, retry }) {
  useEffect(() => console.error(error), [error]);
  return <ScreenError error={error} retry={retry} />;
}
