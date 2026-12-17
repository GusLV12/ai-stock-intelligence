# Auditoría del 16 de diciembre de 2026

Estado auditado: commit `d59c6f1` **más los cambios sin commitear** de la carpeta. Solo lectura: no se corrigió código.

## Resultados de las pruebas

| Prueba | Resultado |
|---|---|
| Caja negra sintética | 39 de 39 |
| e2e (Playwright) | 42 de 42 |
| `ruff check` y `eslint` | Sin errores |
| `makemigrations --check` | Sin cambios pendientes en modelos |
| Sonda de entradas inválidas (89 rutas) | 0 errores 500 |
| Base real (lectura): integridad, claves foráneas, lotes, migraciones | Sin problemas |
| Suite `pytest` completa | EN CURSO |
| `ruff format --check` | 17 archivos sin formatear |

## Hallazgos

### Reproducidos

| # | Prioridad | Hallazgo | Cambio propuesto |
|---|---|---|---|
| H1 | Alta | El efectivo no se lee si la fila se llama `liquidez` (formato del reporte de diciembre): queda vacío sin avisar (`imports/gbm_positions.py`) | Aceptar `efectivo` y `liquidez`; si la sección existe y no se reconoce ninguna fila, avisar |
| H2 | Media | Un reporte con al menos un contrato de opciones se rechaza completo; no se importa ni la parte de acciones | Decidir: importar acciones y avisar de las opciones omitidas, o mantener el rechazo |

### Por lectura

| # | Prioridad | Hallazgo |
|---|---|---|
| H3 | Alta | Los cambios del XLSX de solo lectura (18 archivos y la migración `0005`) llevan días sin commitear: un descarte los pierde, y el código en GitHub todavía aplica el Excel al libro |
| H4 | Media | El libro sigue en las 22 aperturas del 13-nov y el reporte es del 12-dic: Ventas, resultado realizado, XIRR y los eventos del gráfico técnico no reflejan lo operado desde entonces |
| H5 | Media | `Movimientos.js` todavía dice que el XLSX alimenta el historial y que hay movimientos «estimados» tomados de él; ya no se crean |
| H6 | Media | `docs/qa/portafolio-caja-negra.md` conserva las reglas RF-21 a RF-26 de aplicar el XLSX; el ejecutor ya prueba lo contrario |
| H7 | Baja | Código sin uso desde la API: `apply_snapshot_sync`, `apply_opening_balances`, `synced_at`; la ruta `sync-plan` devuelve una comparación, no un plan |
| H8 | Baja | Sin aplicar el Excel, toda baja entre reportes queda «pendiente de revisión» hasta registrar la venta real |
| H9 | Baja | Tipo de cambio y cierres diarios sin actualizar desde el 13-nov (33 días): los valores en MXN y el análisis técnico usan datos viejos |
| H10 | Baja | `codex-plan.toml` sin seguimiento en la raíz: decidir si se versiona o se ignora |

## Sigue abierto de la auditoría anterior
Riesgos por lectura en `pricing` y `technical`, y exactitud financiera sin verificar de `valuations`, `calculators`,
`fundamentals`, `intelligence`, `technical` y `quant` (ver `auditoria-modulos.md`).

## No revisado
El rediseño de pantallas y los commits recientes de la terminal técnica se cubrieron solo con sus pruebas; no se hizo recorrido
visual ni revisión línea por línea. No se probaron proveedores en línea, MCP en vivo, Ollama, Qlib ni Docker.

## Orden propuesto
1. H1. 2. H3 (revisar y commitear). 3. H5 y H6. 4. H4, con los estados de cuenta de noviembre y diciembre. 5. H2, H7 y H9.
