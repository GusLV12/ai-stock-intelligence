"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api } from "./lib/api";
import { backupSummary } from "./lib/backup";

/** Aviso en Portafolio solo si falta un respaldo o el último tiene más de siete días. */
export default function BackupNotice() {
  const [status, setStatus] = useState(null);
  useEffect(() => {
    let alive = true;
    api("/api/v1/settings/backup").then((data) => { if (alive) setStatus(data); }).catch(() => {}); // sin dato no se opina
    return () => { alive = false; };
  }, []);
  if (!status?.stale) return null;
  return <p className="notice warn" role="status">{backupSummary(status)} <Link href="/ajustes">Respaldar en Ajustes</Link></p>;
}
