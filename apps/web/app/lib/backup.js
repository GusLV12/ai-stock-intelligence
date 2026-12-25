import { fmtDateTime } from "./api";

const PLACES = {
  Desktop: "la carpeta «backups» de tu Escritorio",
  BACKUP_DIR: "la carpeta de BACKUP_DIR",
  database: "la carpeta de la base",
};

export const backupPlace = (status) => PLACES[status.where] ?? "la carpeta de respaldos";

/** Qué pasa con el último respaldo, en una frase. */
export function backupSummary(status) {
  if (!status.available) return "No hay una carpeta de respaldos configurada.";
  if (!status.last) return `No hay ningún respaldo en ${backupPlace(status)}.`;
  return `Último respaldo: ${fmtDateTime(status.last)}, en ${backupPlace(status)}.`;
}
