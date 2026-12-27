// Una celda que empiece como fórmula se escribe como texto.
const cell = (value) => {
  let text = String(value ?? "");
  if (/^[=+\-@\t\r]/.test(text) && Number.isNaN(Number(text))) text = `'${text}`;
  return `"${text.replaceAll('"', '""')}"`;
};

/** Texto CSV que Excel abre con acentos. `lines` son listas de celdas; la primera, los títulos. */
export const csvText = (lines) => `\ufeff${lines.map((line) => line.map(cell).join(",")).join("\r\n")}\r\n`;

export function downloadCsv(name, lines) {
  const url = URL.createObjectURL(new Blob([csvText(lines)], { type: "text/csv;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url; link.download = name; link.click();
  URL.revokeObjectURL(url);
}
